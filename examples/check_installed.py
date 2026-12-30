"""Exercise the installed wheel and verify the source distribution."""
import argparse
import json
import subprocess
import tarfile
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--sdist", type=Path, required=True)
    args = parser.parse_args()
    cli = args.cli.resolve(strict=True)
    examples = Path(__file__).parent.resolve()
    with tarfile.open(args.sdist.resolve(strict=True)) as archive:
        files = {member.name.split("/", 1)[-1] for member in archive if member.isfile()}
    required = {"LICENSE", "pyproject.toml", "examples/pass/project.godot", "examples/release_demos.py",
                "src/fixture_doctor/data/check-v4.schema.json", "docs/FIRST_DEPLOYMENT.md"}
    private = sorted(name for name in files if any(part in {".git", ".venv", ".env", "__pycache__"}
                                                   for part in Path(name).parts))
    if private:
        raise RuntimeError(f"Unexpected local material in the source distribution: {private}")
    if not required <= files:
        raise RuntimeError(f"Missing files in the source distribution: {sorted(required - files)}")
    with tempfile.TemporaryDirectory() as directory:
        outside = Path(directory)
        subprocess.run([cli, "--version"], cwd=outside, check=True)
        result = subprocess.run([cli, "check", examples / "pass", "--format", "json"], cwd=outside,
                                capture_output=True, encoding="utf-8", check=True)
        if json.loads(result.stdout)["exit_code"] != 0:
            raise RuntimeError("The installed wheel did not pass the sample scan.")
        import sys
        subprocess.run([sys.executable, examples / "release_demos.py", "--cli", cli,
                        "--reports", outside / "reports"], cwd=outside, check=True)
    print("Installed wheel and source distribution verified.")


if __name__ == "__main__":
    main()
