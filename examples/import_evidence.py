"""Exercise the installed import inspector against a Godot-generated sidecar."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", required=True)
    parser.add_argument("--cli", default="fixture-doctor")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "project.godot").write_text("config_version=5", encoding="utf-8")
        (root / "icon.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16"/></svg>',
            encoding="utf-8",
        )
        subprocess.run([args.godot, "--headless", "--path", root, "--editor", "--import", "--quit"],
                       capture_output=True, check=True, timeout=90)
        command = [args.cli, "inspect-imports", root]
        good = subprocess.run(command, capture_output=True, check=True, encoding="utf-8", timeout=30)
        sidecar = root / "icon.svg.import"
        source = sidecar.read_text(encoding="utf-8")
        broken = source.replace('source_file="res://icon.svg"', 'source_file="res://missing.svg"')
        if broken == source:
            raise RuntimeError("Godot did not generate the expected source declaration.")
        sidecar.write_text(broken, encoding="utf-8")
        bad = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=30)
        report = json.loads(bad.stdout)
        if bad.returncode != 1 or not any(item["code"] == "IMPORT_SOURCE_MISSING" for item in report["findings"]):
            raise RuntimeError("The invalid sidecar did not produce the expected diagnostic.")
        print(json.dumps({"valid": json.loads(good.stdout), "broken": report}, indent=2))


if __name__ == "__main__":
    main()
