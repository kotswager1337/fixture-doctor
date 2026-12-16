import json
import os
import re
import stat
import sys
from dataclasses import asdict
from fnmatch import fnmatchcase
from pathlib import Path

from .graph import dependency_chains
from .scan import decode_path, quoted, redirected, scan, tokens


PRESET = re.compile(r"\[preset\.([0-9]+)\]")
SETTING = re.compile(r"(name|export_filter|exclude_filter)\s*=\s*(.*)")
UNSUPPORTED = re.compile(r"[?\[\]\\]")


def read_presets(path):
    info = path.lstat()
    if redirected(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError("Expected a regular export_presets.cfg.")
    presets = {}
    current = None
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if line.lstrip().startswith("["):
            match = PRESET.fullmatch("".join(tokens(line.strip())))
            current = None if match is None else presets.setdefault(match[1], {})
        elif current is not None and (match := SETTING.fullmatch(line.strip())):
            key, raw = match.groups()
            values = tokens(raw)
            if key in current or len(values) != 1 or not quoted(values[0]):
                raise ValueError(f"Unsupported or duplicate {key} at export_presets.cfg:{number}.")
            current[key] = (decode_path(values[0][1:-1]), number)
    return presets


def add_command(commands):
    parser = commands.add_parser("check-export", help="Find potential resource exclusions in export presets")
    parser.add_argument("project", type=Path)
    parser.add_argument("--preset")
    parser.add_argument("--format", choices=("text", "json"), default="text")


def run_cli(args):
    root = Path(os.path.abspath(args.project))
    result = scan(root)
    try:
        if result.exit_code == 2:
            raise ValueError("The project's static resource scan is incomplete.")
        presets = read_presets(root / "export_presets.cfg")
        if not presets:
            raise ValueError("No export presets found.")
    except (OSError, ValueError) as error:
        print(f"EXPORT_CHECK_ERROR  {error}", file=sys.stderr)
        return 2
    checks = []
    untested = []
    selected = 0
    targets = sorted({edge.target for edge in result.references})
    for key, settings in sorted(presets.items()):
        name = settings.get("name", (key, 0))[0]
        if args.preset is not None and name != args.preset:
            continue
        selected += 1
        mode = settings.get("export_filter", ("all_resources", 0))[0]
        if mode != "all_resources":
            untested.append({"preset": name, "reason": f"Unsupported export_filter {mode!r}"})
            continue
        filters, line = settings.get("exclude_filter", ("", 0))
        for value in (part.strip() for part in filters.split(",") if part.strip()):
            if UNSUPPORTED.search(value) or "**" in value:
                untested.append({"preset": name, "reason": f"Unsupported exclusion pattern {value!r}"})
                continue
            pattern = value.removeprefix("res://")
            for target in targets:
                if not fnmatchcase(target, pattern):
                    continue
                chains = [[asdict(edge) for edge in chain] for chain in dependency_chains(result.references, target)
                          if chain[0].source.lower().endswith(".tscn")]
                if chains:
                    checks.append({"preset": name, "pattern": value, "line": line, "target": target, "scene_chains": chains, "certainty": "suspected"})
    if not selected:
        print(f"EXPORT_CHECK_ERROR  No preset named {args.preset!r}.", file=sys.stderr)
        return 2
    code = 1 if checks else 2 if untested else 0
    if args.format == "json":
        print(json.dumps({"schema_version": 1, "mode": "static_configuration", "export_executed": False,
                          "exit_code": code, "potential_conflicts": checks, "untested": untested},
                         ensure_ascii=True, indent=2))
    else:
        print("Static export configuration analysis. Godot export was not run.")
        for item in checks:
            print(f"POTENTIAL_CONFLICT  {item['preset']}  export_presets.cfg:{item['line']}  {item['target']}  {item['pattern']}")
            for chain in item["scene_chains"]:
                print("  " + " -> ".join(f"{edge['source']}:{edge['line']}" for edge in chain))
        for item in untested:
            print(f"UNCHECKED  {item['preset']}  {item['reason']}")
    return code
