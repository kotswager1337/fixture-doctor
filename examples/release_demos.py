import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def run_demo(name, arguments, expected):
    script = Path(__file__).with_name(name)
    result = subprocess.run([sys.executable, str(script), *arguments], check=False)
    if result.returncode != expected:
        raise RuntimeError(f"{name} returned {result.returncode}; expected {expected}.")


def prove_demos(directory, cli):
    clone_report = directory / "clone-missing.json"
    pr_report = directory / "pr-regression.json"
    run_demo("clone_demo.py", ["missing", "--report", str(clone_report)], 1)
    clone = json.loads(clone_report.read_text(encoding="utf-8"))
    if clone["mode"] != "static" or clone["stages"]["startup"]["executed"]:
        raise RuntimeError("The clone demo unexpectedly executed Godot.")
    expected_asset = "res://assets/player.svg"
    if not any(item["code"] == "MISSING_RESOURCE" and item["reference"] == expected_asset
               for item in clone["stages"]["resources"]["findings"]):
        raise RuntimeError("The clone demo did not report the missing texture.")
    run_demo("review_demo.py", ["fail", "--cli", cli, "--report", str(pr_report)], 1)
    pr = json.loads(pr_report.read_text(encoding="utf-8"))
    if not pr["complete"] or pr["counts"]["new"] != 1:
        raise RuntimeError("The review demo did not report a single new regression.")
    if not any(edge["source"] == "scenes/hospital.tscn"
               for impact in pr["impact"] for chain in impact["scenes"] for edge in chain):
        raise RuntimeError("The review demo did not show the unchanged dependent scene.")
    print("Both release demos reported the expected regressions.")


def main():
    parser = argparse.ArgumentParser(description="Run the fresh clone and PR acceptance demos.")
    parser.add_argument("--cli", default="fixture-doctor")
    parser.add_argument("--reports", type=Path, help="Retain reports under a new directory")
    args = parser.parse_args()
    if args.reports:
        args.reports.mkdir(parents=True, exist_ok=False)
        prove_demos(args.reports.resolve(), args.cli)
    else:
        with tempfile.TemporaryDirectory(prefix="fixture-doctor-release-demos-") as directory:
            prove_demos(Path(directory), args.cli)


if __name__ == "__main__":
    main()
