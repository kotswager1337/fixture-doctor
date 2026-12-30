"""Run the pinned public-project checks against supplied Git checkouts."""
import argparse
import json
import shutil
import subprocess
import tempfile
import sys
from pathlib import Path



def scan(cli, project):
    result = subprocess.run(
        [cli, "check", str(project), "--format", "json"],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    report = json.loads(result.stdout)
    return {
        "exit_code": result.returncode,
        "counts": report["counts"],
        "findings": [
            {key: item[key] for key in ("code", "source", "line", "reference")}
            for item in report["findings"]
        ],
    }


def scan_missing(cli, project, resource):
    relative = Path(resource)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Expected a relative resource path: {resource}")
    with tempfile.TemporaryDirectory() as temporary:
        copied = Path(temporary) / "project"
        shutil.copytree(project, copied)
        target = copied / relative
        target.unlink()
        return scan(cli, copied)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout_root", type=Path)
    parser.add_argument("--cli", default="fixture-doctor")
    parser.add_argument("--observe", action="store_true", help="Print current results without comparing expected output")
    parser.add_argument("--mutations", action="store_true", help="Test removed assets in temporary project copies")
    parser.add_argument("--with-provenance", action="store_true", help="Wrap results with the selected repositories and commits")
    args = parser.parse_args()
    manifest = json.loads(Path(__file__).with_name("public_corpus.json").read_text(encoding="utf-8"))
    mismatches = []
    observed = {}
    for case in manifest:
        checkout = args.checkout_root / case["checkout"]
        commit = subprocess.check_output(
            ["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True
        ).strip()
        if commit != case["commit"]:
            parser.error(f"{checkout}: expected {case['commit']}, got {commit}")
        change = subprocess.check_output(
            ["git", "-C", str(checkout), "status", "--porcelain", "--untracked-files=all", "--", case["project"]],
            text=True,
        ).strip()
        if change:
            parser.error(f"{checkout}: keep {case['project']} at the pinned checkout state.")
        project = checkout / case["project"]
        summary = scan(args.cli, project)
        observed[case["id"]] = summary
        if not args.observe and summary != case["expected"]:
            mismatches.append(case["id"])
        if args.mutations and "missing_resource" in case:
            mutation = case["missing_resource"]
            summary = scan_missing(args.cli, project, mutation["path"])
            key = case["id"] + "-missing-resource"
            observed[key] = summary
            if not args.observe and summary != mutation["expected"]:
                mismatches.append(key)
    if args.with_provenance:
        observed = {"schema_version": 1, "reports": observed, "projects": [
            {key: case[key] for key in ("id", "repository", "commit", "project")} for case in manifest
        ]}
    print(json.dumps(observed, indent=2, ensure_ascii=True))
    if mismatches:
        print(f"Corpus results changed: {', '.join(mismatches)}", file=sys.stderr)
    return int(bool(mismatches))


if __name__ == "__main__":
    sys.exit(main())
