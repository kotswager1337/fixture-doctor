import json
import os
import stat
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path, PurePosixPath

from .scan import EXCLUDED, redirected, scan


def discover(root):
    if any(redirected(path.lstat()) for path in (root, *root.parents)) or not root.is_dir():
        raise ValueError("Choose a directory with no redirected components.")
    projects = set()
    todo = [root]
    while todo:
        current = todo.pop()
        for child in current.iterdir():
            if child.name.casefold() in EXCLUDED:
                continue
            info = child.lstat()
            if redirected(info):
                continue
            if stat.S_ISDIR(info.st_mode):
                todo.append(child)
            elif child.name == "project.godot" and stat.S_ISREG(info.st_mode):
                projects.add(current)
    return projects


def configured_projects(root, path, discovered):
    with path.open("rb") as stream:
        values = tomllib.load(stream).get("projects")
    if not isinstance(values, list) or not values:
        raise ValueError("Set projects to a nonempty array of project directories.")
    known = {item.relative_to(root).as_posix(): item for item in discovered}
    selected = set()
    for value in values:
        if not isinstance(value, str) or not value:
            raise ValueError("Expected project paths in the configuration.")
        relative = PurePosixPath(value)
        if relative.is_absolute() or "\\" in value or ".." in relative.parts or relative.as_posix() not in known:
            raise ValueError(f"No discovered project at {value!r}.")
        selected.add(known[relative.as_posix()])
    return selected


def add_command(commands):
    parser = commands.add_parser("check-all", help="Scan Godot projects separately within a directory")
    parser.add_argument("root", type=Path)
    parser.add_argument("--config", type=Path, help="TOML file with an explicit projects array")
    parser.add_argument("--shard", help="One-based INDEX/TOTAL for a JSON report")
    parser.add_argument("--jobs", type=int, default=1, help="Maximum concurrent project scans (1–32)")
    parser.add_argument("--format", choices=("text", "json"), default="text")


def run_cli(args):
    root = Path(os.path.abspath(args.root))
    try:
        discovered = discover(root)
        selected = configured_projects(root, args.config, discovered) if args.config else discovered
        if not selected:
            raise ValueError("No project.godot files found.")
    except (OSError, ValueError) as error:
        print(f"PROJECTS_ERROR  {error}", file=sys.stderr)
        return 2
    if not 1 <= args.jobs <= 32:
        print("PROJECTS_ERROR  --jobs must be between 1 and 32.", file=sys.stderr)
        return 2
    ordered = sorted(selected, key=lambda path: path.relative_to(root).as_posix())
    metadata = None
    if args.shard:
        try:
            index, total = map(int, args.shard.split("/"))
            if not 1 <= index <= total <= len(ordered) or args.format != "json":
                raise ValueError
        except ValueError:
            print("PROJECTS_ERROR  Use --format json and a valid one-based shard index and total.", file=sys.stderr)
            return 2
        metadata = {"index": index, "total": total,
                    "expected_projects": [path.relative_to(root).as_posix() for path in ordered]}
        ordered = ordered[index - 1::total]
    def scan_project(project):
        nested = {path for path in discovered if path != project and path.is_relative_to(project)}
        try:
            result = scan(project, nested_projects=nested)
        except OSError as error:
            return {"project": project.relative_to(root).as_posix(), "exit_code": 2,
                    "files_scanned": 0, "references_checked": 0, "uid_checks": [],
                    "findings": [{"source": ".", "line": 0, "code": "PROJECT_READ_ERROR",
                                  "reference": "", "hint": error.strerror or str(error), "severity": "error"}]}
        return {
            "project": project.relative_to(root).as_posix(), "exit_code": result.exit_code,
            "files_scanned": result.files_scanned, "references_checked": result.references_checked,
            "findings": [asdict(item) for item in result.findings], "uid_checks": result.uid_checks,
        }

    if args.jobs == 1:
        projects = list(map(scan_project, ordered))
    else:
        with ThreadPoolExecutor(max_workers=min(args.jobs, len(ordered))) as executor:
            projects = list(executor.map(scan_project, ordered))
    code = max(project["exit_code"] for project in projects)
    if args.format == "json":
        report = {"schema_version": 1, "exit_code": code, "projects": projects}
        if metadata:
            report["shard"] = metadata
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        for project in projects:
            print(f"{['PASS', 'FAIL', 'ERROR'][project['exit_code']]}  {project['project']}")
            for item in project["findings"]:
                print(f"  {item['source']}:{item['line']}  {item['code']}  {item['reference']}")
    return code
