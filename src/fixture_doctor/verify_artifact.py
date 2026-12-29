import email.parser
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path


DIGEST = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")


def embedded_version(path):
    if path.suffix.lower() not in {".whl", ".zip"}:
        return None
    with zipfile.ZipFile(path) as archive:
        if path.suffix.lower() == ".whl":
            members = [info for info in archive.infolist() if info.filename.endswith(".dist-info/METADATA")]
            if len(members) != 1 or members[0].file_size > 256000:
                raise ValueError("Expected one wheel METADATA file.")
            metadata = email.parser.BytesParser().parsebytes(archive.read(members[0]))
            return metadata.get("Version")
        records = [info for info in archive.infolist() if info.filename == "fixture-release.json"]
        if not records:
            return None
        if len(records) != 1 or records[0].file_size > 16384:
            raise ValueError("Invalid fixture-release.json member.")
        data = json.loads(archive.read(records[0]))
        if not isinstance(data, dict) or not isinstance(data.get("version"), str):
            raise ValueError("Invalid embedded artifact version.")
        return data["version"]


def verify(args):
    record = json.loads(args.metadata.read_text(encoding="utf-8-sig"))
    if not isinstance(record, dict):
        raise ValueError("Expected a JSON metadata object.")
    sha = record.get("sha256")
    version = record.get("version")
    commit = record.get("commit")
    if not isinstance(sha, str) or not DIGEST.fullmatch(sha) or not isinstance(version, str) or not version:
        raise ValueError("Metadata must supply sha256 and version.")
    if commit is not None and (not isinstance(commit, str) or not COMMIT.fullmatch(commit)):
        raise ValueError("Commit must be a full lowercase Git SHA.")
    with args.artifact.open("rb") as file:
        observed = hashlib.file_digest(file, "sha256").hexdigest()
    embedded = embedded_version(args.artifact) if observed == sha else None
    failures = []
    if observed != sha:
        failures.append("digest_mismatch")
    if version != args.version or (embedded is not None and embedded != version):
        failures.append("version_mismatch")
    if args.commit and commit != args.commit:
        failures.append("commit_claim_mismatch")
    return {"schema_version": 1, "sha256": observed, "version_claim": version,
            "embedded_version": embedded, "commit_claim": commit,
            "provenance": "metadata_claim_only" if commit else "unavailable",
            "checks": {"bytes": "match" if observed == sha else "mismatch",
                       "embedded_version": ("match" if embedded == version else "mismatch") if embedded else "unavailable",
                       "commit": "claim_compared" if args.commit else "not_requested"},
            "expectations": {"sha256": sha, "version": args.version, "commit_claim": args.commit},
            "failures": failures, "exit_code": int(bool(failures))}


def add_command(commands):
    parser = commands.add_parser("verify-artifact", help="Verify package bytes and compare release metadata claims")
    parser.add_argument("artifact", type=Path)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("--version", required=True, help="Expected package version")
    parser.add_argument("--commit", help="Expected full commit claim, when available")


def run_cli(args):
    try:
        if args.commit and not COMMIT.fullmatch(args.commit):
            raise ValueError("Expected a full lowercase Git SHA.")
        report = verify(args)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as error:
        print(f"ARTIFACT_ERROR  {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return report["exit_code"]
