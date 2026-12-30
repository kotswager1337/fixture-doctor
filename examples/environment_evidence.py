"""Record the tool and interpreter used by a release verification run."""
import argparse
import json
import platform
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", default="fixture-doctor")
    args = parser.parse_args()
    version = subprocess.check_output([args.cli, "--version"], encoding="utf-8", timeout=10).strip()
    print(json.dumps({"cli": Path(args.cli).name, "fixture_doctor": version,
                      "python": platform.python_version(), "system": platform.system()}, indent=2))


if __name__ == "__main__":
    main()
