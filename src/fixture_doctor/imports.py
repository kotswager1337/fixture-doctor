"""Inspect declared Godot source-side import metadata without running Godot."""
import json
import os
import re
import stat
import sys
from collections import Counter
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
    by_importer = Counter()
    for sidecar in import_files(root, traversal_error, lambda path: skipped.append(path.relative_to(root).as_posix())):
        checked += 1
        source = sidecar.relative_to(root).as_posix()
        try:
            values = fields(sidecar)
            importer, _ = values.get(("remap", "importer"), (None, 0))
            by_importer[importer or "(unspecified)"] += 1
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
    by_directory = Counter(Path(item["source"]).parent.as_posix() for item in findings)
    code = max((2 if item["code"] == "IMPORT_METADATA_UNREADABLE" else 1 for item in findings), default=0)
    return {"schema_version": 1, "scope": {"generated_cache": "excluded", "runs_importer": False},
            "checked_sidecars": checked, "sidecars_by_importer": dict(sorted(by_importer.items())),
            "findings_by_directory": dict(sorted(by_directory.items())), "skipped_redirections": sorted(skipped), "findings": findings, "exit_code": code}


def compare(before, after):
    def identities(report):
        if not isinstance(report, dict) or report.get("schema_version") != 1 or not isinstance(report.get("findings"), list):
            raise ValueError("Expected a schema 1 import report.")
        return {(item["source"], item["code"], item.get("reference", "")) for item in report["findings"]}

    old, new = identities(before), identities(after)
    complete = before.get("exit_code") in (0, 1) and after.get("exit_code") in (0, 1)
    return {"schema_version": 1, "complete": complete, "observed_new": sorted(new - old),
            "resolved": sorted(old - new) if complete else [], "exit_code": 0 if complete else 2}


def compare_cli(args):
    try:
        report = compare(*(json.loads(path.read_text(encoding="utf-8-sig")) for path in (args.before, args.after)))
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"IMPORT_COMPARE_ERROR  {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return report["exit_code"]


def add_command(commands):
    comparison = commands.add_parser("compare-imports", help="Compare two saved import reports")
    comparison.add_argument("before", type=Path)
    comparison.add_argument("after", type=Path)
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
