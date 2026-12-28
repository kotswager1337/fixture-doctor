"""Inspect declared Godot source-side import metadata without running Godot."""
import json
import os
import re
import stat
import sys
from pathlib import Path

from .graph import resource_name
from .scan import EXCLUDED, check_reference, redirected


FIELD = re.compile(r'^([a-z_]+)\s*=\s*("(?:\\.|[^"\\])*")\s*$')


def import_files(root, on_error, on_redirect):
    def walk_error(error):
        directory = Path(error.filename) if error.filename else root
        on_error(directory, error)

    for directory, children, names in os.walk(root, followlinks=False, onerror=walk_error):
        folder = Path(directory)
        safe_children = []
        for name in sorted(children):
            if name.casefold() in EXCLUDED:
                continue
            path = folder / name
            try:
                if not redirected(path.lstat()):
                    safe_children.append(name)
                else:
                    on_redirect(path)
            except OSError as error:
                on_error(path, error)
        children[:] = safe_children
        for name in sorted(names):
            if not name.endswith(".import"):
                continue
            path = folder / name
            try:
                info = path.lstat()
            except OSError as error:
                on_error(path, error)
                continue
            if redirected(info):
                on_redirect(path)
            elif stat.S_ISREG(info.st_mode):
                yield path


def fields(path):
    section = None
    values = {}
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
        elif match := FIELD.fullmatch(line):
            key = section, match[1]
            if key in values and key in {("remap", "importer"), ("deps", "source_file")}:
                raise ValueError(f"Duplicate [{section}] {match[1]} at line {number}.")
            values[key] = (json.loads(match[2]), number)
    return values


def inspect(root):
    if not (root / "project.godot").is_file():
        raise ValueError("Expected a project.godot file.")
    findings = []
    def traversal_error(path, error):
        findings.append({"code": "IMPORT_METADATA_UNREADABLE", "source": path.relative_to(root).as_posix(),
                         "line": 0, "detail": str(error)})

    skipped = []
    checked = 0
    for sidecar in import_files(root, traversal_error, lambda path: skipped.append(path.relative_to(root).as_posix())):
        checked += 1
        source = sidecar.relative_to(root).as_posix()
        try:
            values = fields(sidecar)
            importer, _ = values.get(("remap", "importer"), (None, 0))
            if importer is not None and not importer.strip():
                raise ValueError("The declared importer name is empty.")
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
        def record(code, detail, severity="problem", found=None):
            names = {"MISSING_RESOURCE": "IMPORT_SOURCE_MISSING", "CASE_MISMATCH": "IMPORT_SOURCE_CASE_MISMATCH"}
            item = {"code": names.get(code, code), "source": source, "line": line, "reference": declared}
            if found:
                item["found"] = found
            findings.append(item)

        check_reference(root, declared, record)
    code = max((2 if item["code"] == "IMPORT_METADATA_UNREADABLE" else 1 for item in findings), default=0)
    return {"schema_version": 1, "scope": {"generated_cache": "excluded", "runs_importer": False},
            "checked_sidecars": checked, "skipped_redirections": sorted(skipped), "findings": findings, "exit_code": code}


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
