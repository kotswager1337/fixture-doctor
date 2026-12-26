"""Inspect declared Godot source-side import metadata without running Godot."""
import json
import os
import re
import sys
from pathlib import Path

from .graph import resource_name
from .scan import EXCLUDED, redirected


FIELD = re.compile(r'^([a-z_]+)\s*=\s*("(?:\\.|[^"\\])*")\s*$')


def import_files(root):
    for directory, children, names in os.walk(root, followlinks=False):
        folder = Path(directory)
        children[:] = sorted(name for name in children if name.casefold() not in EXCLUDED
                             and not redirected((folder / name).lstat()))
        for name in sorted(names):
            if name.endswith(".import"):
                path = folder / name
                if not redirected(path.lstat()) and path.is_file():
                    yield path


def fields(path):
    section = None
    values = {}
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
        elif match := FIELD.fullmatch(line):
            values[section, match[1]] = (json.loads(match[2]), number)
    return values


def inspect(root):
    if not (root / "project.godot").is_file():
        raise ValueError("Expected a project.godot file.")
    findings = []
    checked = 0
    for sidecar in import_files(root):
        checked += 1
        source = sidecar.relative_to(root).as_posix()
        try:
            values = fields(sidecar)
            importer, _ = values.get(("remap", "importer"), (None, 0))
            declared, line = values.get(("deps", "source_file"), (None, 0))
            if declared is None and importer in {"keep", "skip"}:
                continue
            if not declared or not declared.startswith("res://"):
                raise ValueError("Expected a res:// source_file under [deps].")
            relative = resource_name(declared)
        except (OSError, ValueError) as error:
            findings.append({"code": "IMPORT_METADATA_UNREADABLE", "source": source, "line": 0, "detail": str(error)})
            continue
        if relative != source.removesuffix(".import"):
            findings.append({"code": "IMPORT_SOURCE_MISMATCH", "source": source, "line": line, "reference": declared})
        if not (root / relative).is_file():
            findings.append({"code": "IMPORT_SOURCE_MISSING", "source": source, "line": line, "reference": declared})
    code = max((2 if item["code"] == "IMPORT_METADATA_UNREADABLE" else 1 for item in findings), default=0)
    return {"schema_version": 1, "checked_sidecars": checked, "findings": findings, "exit_code": code}


def add_command(commands):
    parser = commands.add_parser("inspect-imports", help="Check project source-file references in Godot import metadata")
    parser.add_argument("project", type=Path)


def run_cli(args):
    try:
        report = inspect(args.project)
    except (OSError, ValueError) as error:
        print(f"IMPORT_ERROR  {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return report["exit_code"]
