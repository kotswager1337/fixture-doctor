"""Exercise the ordered desktop startup protocol in a disposable process."""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", default="fixture-doctor")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "probe.py"
        probe.write_text('print("BOOT")\nprint("DATA")\nprint("READY")\n', encoding="utf-8")
        run = subprocess.run([args.cli, "test-desktop", sys.executable, "--trusted",
                              f"--argument={probe}", "--step", "boot=BOOT", "--step", "data=DATA", "--ready", "READY"],
                             capture_output=True, encoding="utf-8", check=True, timeout=30)
        report = json.loads(run.stdout)
        if report["completed_steps"] != ["boot", "data", "ready"]:
            raise RuntimeError("The readiness sequence was not fully observed.")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
