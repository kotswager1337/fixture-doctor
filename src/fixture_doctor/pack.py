import fnmatch
import hashlib
import json
import re
import stat
import sys
import tomllib
import zipfile
from pathlib import Path, PurePosixPath


REMAP = re.compile(r'^path(?:\.[a-zA-Z0-9_]+)?\s*=\s*"res://([^"\\]+)"\s*$')


def zip_path(name):
    parts = name.split("/")
    return bool(name and "\\" not in name and ":" not in name and all(
        part not in {"", ".", ".."} for part in parts
    ))


def inventory(path):
    files = {}
    mapping = {}
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if not zip_path(name) or name in files or stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError(f"Unsupported, repeated or redirected archive member {name!r}.")
            with archive.open(info) as file:
                fingerprint = hashlib.file_digest(file, "sha256").hexdigest()
            files[name] = {"path": name, "size": info.file_size, "sha256": fingerprint}
            if name.endswith((".import", ".remap")) and info.file_size <= 65536:
                with archive.open(info) as file:
                    lines = file.read().decode("utf-8-sig", errors="replace").splitlines()
                section = None
                for line in lines:
                    value = line.strip()
                    if value.startswith("["):
                        section = value
                    if section == "[remap]" and (match := REMAP.fullmatch(value)):
                        target = match[1]
                        mapping.setdefault(name, set()).add(target)
    mappings = []
    for sidecar, targets in sorted(mapping.items()):
        source = str(PurePosixPath(sidecar).with_suffix(""))
        for target in sorted(targets):
            mappings.append({"source": source, "artifact_path": target,
                             "status": "confirmed" if target in files else "unverified"})
    confirmed = {item["artifact_path"] for item in mappings if item["status"] == "confirmed"}
    unknown = sorted(name for name in files if name.startswith(".godot/") and name not in confirmed)
    return {"schema_version": 1, "format": "zip", "files": [files[name] for name in sorted(files)],
            "mappings": mappings, "unknown_mappings": unknown}


def add_command(commands):
    parser = commands.add_parser("inspect-pack", help="Inventory a ZIP resource package without extracting files")
    parser.add_argument("archive", type=Path)


def run_cli(args):
    try:
        if args.archive.suffix.lower() != ".zip":
            raise ValueError("This inspector supports ZIP resource packages.")
        report = inventory(args.archive)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
        print(f"PACK_ERROR  {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0

def add_policy_command(commands):
    parser = commands.add_parser("check-pack", help="Validate a release ZIP against a platform contract")
    parser.add_argument("archive", type=Path)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--platform", required=True)


def run_policy(args):
    try:
        with args.contract.open("rb") as stream:
            data = tomllib.load(stream)
        policy = data["platform"][args.platform]
        required_fields = {"required", "format", "max_uncompressed_bytes"}
        if not isinstance(policy, dict) or not required_fields <= policy.keys() or policy.keys() - required_fields - {"max_archive_bytes", "archive_name"}:
            raise ValueError("A platform requires required, format and max_uncompressed_bytes.")
        required, format_name, limit = (policy[key] for key in ("required", "format", "max_uncompressed_bytes"))
        if format_name != "zip" or type(limit) is not int or limit < 0:
            raise ValueError("Use format=zip and a nonnegative byte limit.")
        if not isinstance(required, list) or not all(isinstance(item, str) and zip_path(item) for item in required):
            raise ValueError("required must list archive-relative paths.")
        archive_limit = policy.get("max_archive_bytes")
        if archive_limit is not None and (type(archive_limit) is not int or archive_limit < 0):
            raise ValueError("max_archive_bytes must be a nonnegative integer.")
        pattern = policy.get("archive_name")
        if pattern is not None and (not isinstance(pattern, str) or not zip_path(pattern) or "/" in pattern):
            raise ValueError("archive_name must be a filename pattern.")
        reasons = []
        if pattern and not fnmatch.fnmatchcase(args.archive.name, pattern):
            reasons.append("archive_name_mismatch")
        missing = []
        archive_bytes = None
        if args.archive.suffix.casefold() != ".zip":
            reasons.append("wrong_format")
            total = None
        else:
            archive_bytes = args.archive.stat().st_size
            if archive_limit is not None and archive_bytes > archive_limit:
                reasons.append("archive_size_limit_exceeded")
            report = inventory(args.archive)
            files = {item["path"]: item for item in report["files"]}
            missing = sorted(set(required) - files.keys())
            total = sum(item["size"] for item in files.values())
            if missing:
                reasons.append("required_file_missing")
            if total > limit:
                reasons.append("size_limit_exceeded")
        result = {"schema_version": 1, "platform": args.platform, "violations": reasons,
                  "missing": missing, "total_uncompressed_bytes": total,
                  "archive_bytes": archive_bytes, "max_archive_bytes": archive_limit,
                  "max_uncompressed_bytes": limit, "exit_code": int(bool(reasons))}
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
        print(f"PACK_CONTRACT_ERROR  {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return result["exit_code"]


def add_compare_command(commands):
    parser = commands.add_parser("compare-packs", help="Compare ZIP package files and uncompressed bytes")
    parser.add_argument("base", type=Path)
    parser.add_argument("head", type=Path)
    parser.add_argument("--max-growth-bytes", type=int)
    parser.add_argument("--fail-on-removal", action="store_true")
    parser.add_argument("--details", action="store_true", help="Include before and after byte counts and digests")


def run_compare(args):
    try:
        if any(path.suffix.lower() != ".zip" for path in (args.base, args.head)):
            raise ValueError("Both packages must be ZIP exports.")
        if args.max_growth_bytes is not None and args.max_growth_bytes < 0:
            raise ValueError("The size-growth limit must be nonnegative.")
        base, head = ({entry["path"]: entry for entry in inventory(path)["files"]} for path in (args.base, args.head))
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
        print(f"PACK_ERROR  {error}", file=sys.stderr)
        return 2
    removed = sorted(base.keys() - head.keys())
    added = sorted(head.keys() - base.keys())
    changed = sorted(name for name in head.keys() & base.keys() if base[name]["sha256"] != head[name]["sha256"])
    old_bytes = sum(item["size"] for item in base.values())
    new_bytes = sum(item["size"] for item in head.values())
    delta = new_bytes - old_bytes
    exceeded = args.max_growth_bytes is not None and delta > args.max_growth_bytes
    code = int(exceeded or (args.fail_on_removal and bool(removed)))
    report = {"schema_version": 1, "added": added, "removed": removed, "changed": changed,
              "base_bytes": old_bytes, "head_bytes": new_bytes, "delta_bytes": delta, "limit_exceeded": exceeded,
              "exit_code": code}
    if args.details:
        report["entries"] = [
            {"path": path, "before": base.get(path), "after": head.get(path)}
            for path in sorted(removed + added + changed)
        ]
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return code
