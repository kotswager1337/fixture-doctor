import json
import sys
from pathlib import Path


def identifier(value):
    if (not isinstance(value, dict) or value.get("schema_version") != 1
        or not isinstance(value.get("shard"), dict) or not isinstance(value.get("projects"), list)):
        raise ValueError("Invalid shard report shape.")
    info = value["shard"]
    index, total, names = info.get("index"), info.get("total"), info.get("expected_projects")
    if (type(index) is not int or type(total) is not int or not isinstance(names, list)
        or any(not isinstance(name, str) or not name for name in names) or names != sorted(set(names))
        or not 1 <= index <= total <= len(names)):
        raise ValueError("Invalid shard assignment.")
    projects = value["projects"]
    if any(not isinstance(item, dict) or type(item.get("exit_code")) is not int
           or item["exit_code"] not in (0, 1, 2) or not isinstance(item.get("findings"), list) for item in projects):
        raise ValueError("Invalid project result.")
    if [project.get("project") for project in projects] != names[index - 1::total]:
        raise ValueError("Shard does not contain its assigned projects exactly once.")
    if value.get("exit_code") != max(item["exit_code"] for item in projects):
        raise ValueError("Shard exit status is inconsistent.")
    return index, total, names, projects


def merge(paths):
    by_index = {}
    manifest = None
    for path in paths:
        index, total, names, projects = identifier(json.loads(path.read_text(encoding="utf-8-sig")))
        if index in by_index:
            raise ValueError(f"Shard {index} is repeated.")
        if manifest is not None and manifest != (total, names):
            raise ValueError("Shard plans do not match.")
        manifest = (total, names)
        by_index[index] = projects
    if manifest is None or len(by_index) != manifest[0]:
        found = sorted(by_index)
        expected = manifest[0] if manifest is not None else "unknown"
        raise ValueError(f"Incomplete shard set: received {found}; expected {expected} total.")
    projects = sorted((item for items in by_index.values() for item in items), key=lambda item: item["project"])
    return {"schema_version": 1, "exit_code": max(item["exit_code"] for item in projects), "projects": projects}


def add_command(commands):
    parser = commands.add_parser("merge-shards", help="Merge a complete set of check-all shard reports")
    parser.add_argument("reports", nargs="+", type=Path)


def run_cli(args):
    try:
        combined = merge(args.reports)
    except (OSError, ValueError) as error:
        print(f"SHARD_ERROR  {error}", file=sys.stderr)
        return 2
    print(json.dumps(combined, ensure_ascii=True, indent=2))
    return combined["exit_code"]
