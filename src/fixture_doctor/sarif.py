import json
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import quote

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"


def convert(report):
    if not isinstance(report, dict):
        raise ValueError("Expected a JSON report object.")
    policy = {}
    if "new" in report and "existing" in report:
        findings = [(item, "new") for item in report["new"]]
        findings += [(item, "unchanged") for item in report["existing"]]
        project = report.get("project_dir") or "."
    elif isinstance(report.get("findings"), list):
        findings = [(item, None) for item in report["findings"]]
        project = "."
        decisions = report.get("rule_decisions", [])
        if not isinstance(decisions, list):
            raise ValueError("Expected rule_decisions to be a list.")
        for decision in decisions:
            if not isinstance(decision, dict):
                raise ValueError("Invalid rule decision.")
            index = decision.get("finding_index")
            level = decision.get("effective_level")
            if type(index) is not int or not 0 <= index < len(findings) or index in policy:
                raise ValueError("Invalid or duplicate rule decision index.")
            if level not in ("off", "warning", "error"):
                raise ValueError("Invalid effective rule level.")
            policy[index] = level
    else:
        raise ValueError("Expected a Fixture Doctor check or review-pr report.")
    rules = {}
    results = []
    for index, (finding, baseline) in enumerate(findings):
        if not isinstance(finding, dict):
            raise ValueError("Invalid finding record.")
        code = finding.get("code")
        original = finding.get("source")
        if not isinstance(code, str) or not code or not isinstance(original, str) or not isinstance(project, str):
            raise ValueError("Finding is missing its code or source.")
        path = PurePosixPath(project) / original
        if path.is_absolute() or ".." in path.parts or ":" in path.as_posix() or "\\" in path.as_posix():
            raise ValueError("SARIF requires repository-relative source paths.")
        number = finding.get("line")
        if type(number) is not int or number < 1:
            raise ValueError("Finding line must be a positive integer.")
        level = "note" if finding.get("severity") == "scope" else "error"
        if finding.get("severity") == "problem":
            level = {"off": "none", "warning": "warning", "error": "error"}.get(policy.get(index), level)
        rules.setdefault(code, {"id": code, "name": code})
        result = {
            "ruleId": code,
            "level": level,
            "message": {"text": str(finding.get("hint") or code)},
            "locations": [{"physicalLocation": {
                "artifactLocation": {"uri": quote(path.as_posix(), safe="/")},
                "region": {"startLine": number},
            }}],
        }
        if baseline:
            result["baselineState"] = baseline
        if isinstance(finding.get("finding_id"), str):
            result["partialFingerprints"] = {"fixtureDoctorFinding/v1": finding["finding_id"]}
        results.append(result)
    return {"$schema": SARIF_SCHEMA, "version": "2.1.0", "runs": [{
        "tool": {"driver": {"name": "Fixture Doctor", "rules": list(rules.values())}}, "results": results,
    }]}


def add_command(commands):
    parser = commands.add_parser("sarif", help="Convert a check or PR JSON report to SARIF 2.1.0")
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path)


def run_cli(args):
    try:
        report = convert(json.loads(args.input.read_text(encoding="utf-8-sig")))
        contents = json.dumps(report, ensure_ascii=True, indent=2)
        if args.output:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(contents + "\n")
        else:
            print(contents)
    except (OSError, ValueError, TypeError) as error:
        print(f"SARIF_ERROR  {error}", file=sys.stderr)
        return 2
    return 0
