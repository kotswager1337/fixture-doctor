"""Run the pinned public-project checks against supplied Git checkouts."""
import argparse
import json
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout_root", type=Path)
    parser.add_argument("--cli", default="fixture-doctor")
    parser.add_argument("--observe", action="store_true", help="Print current results without comparing expected output")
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
        result = subprocess.run(
            [args.cli, "check", str(checkout / case["project"]), "--format", "json"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        report = json.loads(result.stdout)
        summary = {
            "exit_code": result.returncode,
            "counts": report["counts"],
            "findings": [
                {key: item[key] for key in ("code", "source", "line", "reference")}
                for item in report["findings"]
            ],
        }
        observed[case["id"]] = summary
        if not args.observe and summary != case["expected"]:
            mismatches.append(case["id"])
    print(json.dumps(observed, indent=2, ensure_ascii=True))
    if mismatches:
        print(f"Corpus results changed: {', '.join(mismatches)}", file=sys.stderr)
    return int(bool(mismatches))


if __name__ == "__main__":
    sys.exit(main())
