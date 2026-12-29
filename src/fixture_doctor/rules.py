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


def explain_finding(report, finding_id, line):
    if not isinstance(report, dict) or report.get("schema_version") != 4:
        raise ValueError("Expected a schema 4 check or review-pr report.")
    groups = ("findings",) if "findings" in report else ("new", "existing", "resolved")
    decisions = {item["finding_index"]: item for item in report.get("rule_decisions", [])}
    matches = []
    for group in groups:
        for index, finding in enumerate(report.get(group, [])):
            if finding.get("finding_id") != finding_id or (line is not None and finding.get("line") != line):
                continue
            matches.append({"group": group, "finding": finding,
                            "rule_decision": decisions.get(index) if group == "findings" else None})
    if not matches:
        raise ValueError("Finding not found in the selected report.")
    return {"tool_version": report.get("tool_version"), "matches": matches, "scope": report.get("scope"),
            "scope_explanations": sorted({item["finding"].get("hint", "") for item in matches
                                          if item["finding"].get("severity") == "scope"}),
            "commits": {key: report[key] for key in ("base_commit", "head_commit") if key in report},
            "locations": sorted({(item["finding"]["source"], item["finding"]["line"]) for item in matches}),
            "reproduce_command": "check" if groups == ("findings",) else "review-pr"}


def add_command(commands):
    parser = commands.add_parser("explain", help="Explain the configuration applicable to a rule and path")
    parser.add_argument("rule", nargs="?")
    parser.add_argument("source", nargs="?")
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--finding-id")
    parser.add_argument("--line", type=int)


def run_cli(args):
    try:
        if args.report is not None:
            if not args.finding_id or args.rule or args.source or args.rules:
                raise ValueError("Use --report with --finding-id and an optional --line.")
            data = json.loads(args.report.read_text(encoding="utf-8-sig"))
            result = explain_finding(data, args.finding_id, args.line)
            print(json.dumps(result, ensure_ascii=True, indent=2))
            return 0
        if not args.rule or not args.source or not args.rules or args.finding_id or args.line is not None:
            raise ValueError("Supply a rule code, project-relative source and --rules.")
        if not RULE.fullmatch(args.rule) or invalid_path(args.source):
            raise ValueError("Supply a rule code and a project-relative source path.")
        config = load(args.rules)
        result = explain(config, args.rule, args.source)
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
        print(f"RULES_ERROR  {error}", file=sys.stderr)
        return 2
    result["decision_source"] = (
        "exception" if result["exceptions"] else "configured" if args.rule in config[0] else "default"
    )
    print(json.dumps({"rule": args.rule, "source": args.source, **result}, ensure_ascii=True, indent=2))
    return 0
