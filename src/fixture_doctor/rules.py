import fnmatch
import json
import re
import sys
import tomllib
from pathlib import Path


RULE = re.compile(r"[A-Z][A-Z0-9_]*")
LEVELS = {"error", "warning", "off"}


def invalid_path(pattern):
    return not pattern or pattern.startswith("/") or "\\" in pattern or ":" in pattern or (
        any(part in {"", ".", ".."} for part in pattern.split("/"))
    )


def load(path):
    if path is None:
        return {}, []
    with path.open("rb") as stream:
        config = tomllib.load(stream)
    if set(config) - {"rules", "exceptions"}:
        raise ValueError("Only rules and exceptions are supported.")
    levels = config.get("rules", {})
    exceptions = config.get("exceptions", [])
    if not isinstance(levels, dict) or not isinstance(exceptions, list):
        raise ValueError("Use a rules table and an array of exception tables.")
    for code, level in levels.items():
        if not RULE.fullmatch(code) or not isinstance(level, str) or level not in LEVELS:
            raise ValueError(f"Invalid rule or level for {code!r}.")
    for exception in exceptions:
        if not isinstance(exception, dict) or set(exception) != {"rule", "path", "reason"}:
            raise ValueError("Exceptions require a rule, project-relative path, and reason.")
        code, pattern, reason = (exception[key] for key in ("rule", "path", "reason"))
        if not all(isinstance(value, str) for value in (code, pattern, reason)):
            raise ValueError("Exception fields must be strings.")
        if not RULE.fullmatch(code) or invalid_path(pattern) or not reason.strip():
            raise ValueError("Invalid exception rule, path, or reason.")
    return levels, exceptions


def explain(config, code, source, default="error"):
    levels, exceptions = config
    matching = [item for item in exceptions
                if item["rule"] == code and fnmatch.fnmatchcase(source, item["path"])]
    if matching:
        return {"effective_level": "off", "rule_level": levels.get(code, default), "exceptions": matching}
    return {"effective_level": levels.get(code, default), "rule_level": levels.get(code, default), "exceptions": []}


def add_command(commands):
    parser = commands.add_parser("explain", help="Explain the configuration applicable to a rule and path")
    parser.add_argument("rule")
    parser.add_argument("source")
    parser.add_argument("--rules", type=Path, required=True)


def run_cli(args):
    try:
        if not RULE.fullmatch(args.rule) or invalid_path(args.source):
            raise ValueError("Supply a rule code and a project-relative source path.")
        result = explain(load(args.rules), args.rule, args.source)
    except (OSError, ValueError) as error:
        print(f"RULES_ERROR  {error}", file=sys.stderr)
        return 2
    print(json.dumps({"rule": args.rule, "source": args.source, **result}, ensure_ascii=True, indent=2))
    return 0
