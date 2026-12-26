"""Run the trusted fixture through the same checks with each selected editor."""
import argparse
import hashlib
import json
import platform
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", action="append", type=Path, required=True, help="Editor executable (repeatable)")
    args = parser.parse_args()
    rows = []
    environment = {
        "os": platform.system(),
        "os_release": platform.release(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
    }
    with tempfile.TemporaryDirectory(prefix="fixture-doctor-matrix-") as directory:
        for index, editor in enumerate(args.godot):
            editor = editor.resolve()
            if not editor.is_file():
                rows.append({"binary": editor.name, "status": "SKIPPED", "reason": "Editor missing"})
                continue
            with editor.open("rb") as stream:
                binary = {"binary": editor.name, "binary_sha256": hashlib.file_digest(stream, "sha256").hexdigest()}
            report_path = Path(directory) / f"{index}.json"
            process = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("clone_demo.py")),
                 "tracked", "--godot", str(editor), "--report", str(report_path)],
                capture_output=True, encoding="utf-8", errors="replace", timeout=600, check=False,
            )
            if not report_path.is_file():
                rows.append({**binary, "status": "ERROR", "reason": process.stderr.strip()})
                continue
            report = json.loads(report_path.read_text(encoding="utf-8"))
            rows.append({**binary, "godot_version": report["godot_version"],
                         "status": report["status"], "reason": report["reason"],
                         "stages": {name: stage["status"] for name, stage in report["stages"].items()}})
    print(json.dumps({"schema_version": 1, "environment": environment, "results": rows}, indent=2))
    if any(row["status"] in {"ERROR", "SKIPPED"} for row in rows):
        return 2
    return int(any(row["status"] != "PASS" for row in rows))


if __name__ == "__main__":
    sys.exit(main())
