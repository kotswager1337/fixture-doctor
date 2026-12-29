import json
import os
import sys
from collections import Counter
from pathlib import Path


FIELDS = ("code", "source", "reference", "reference_type", "found")


def problem_key(finding):
    return tuple(getattr(finding, name) for name in FIELDS)


def read_baseline(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("Unsupported baseline schema.")
    entries = data.get("problems")
    if not isinstance(entries, list):
        raise ValueError("Expected a list of baseline problems.")
    counts = Counter()
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {*FIELDS, "count"}:
            raise ValueError("Invalid baseline record.")
        key = tuple(entry[field] for field in FIELDS)
        if any(not isinstance(value, str) for value in key[:3]) or any(
            value is not None and not isinstance(value, str) for value in key[3:]
        ):
            raise ValueError("Invalid baseline problem identity.")
        if type(entry["count"]) is not int or entry["count"] < 1 or key in seen:
            raise ValueError("Invalid or duplicate baseline count.")
        seen.add(key)
        counts[key] = entry["count"]
    return counts


def classify(findings, counts):
    entries = []
    new = existing = 0
    for index, finding in enumerate(findings):
        if finding.severity != "problem":
            continue
        key = problem_key(finding)
        if counts[key]:
            counts[key] -= 1
            existing += 1
            status = "existing"
        else:
            new += 1
            status = "new"
        entries.append({"finding_index": index, "status": status, "source": finding.source,
                        "line": finding.line, "code": finding.code, "finding_id": finding.finding_id})
    return {"new": new, "existing": existing, "entries": entries}


def compare(before, after):
    old, new = read_baseline(before), read_baseline(after)
    def records(counts):
        return [dict(zip(FIELDS, key), count=counts[key])
                for key in sorted(counts, key=lambda value: json.dumps(value, ensure_ascii=True))]
    return {"schema_version": 1, "added": records(new - old), "removed": records(old - new)}


def compare_cli(args):
    try:
        report = compare(args.before, args.after)
    except (OSError, ValueError) as error:
        print(f"BASELINE_COMPARE_ERROR  {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


def add_command(commands):
    diff = commands.add_parser("compare-baselines", help="Compare problem identities and multiplicities")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    parser = commands.add_parser("baseline", help="Save existing scan problems in a new baseline file")
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)


def run_cli(args, scan):
    result = scan(Path(os.path.abspath(args.project)))
    if result.exit_code == 2:
        print("BASELINE_ERROR  Fix incomplete scan diagnostics before creating a baseline.", file=sys.stderr)
        return 2
    counts = Counter(problem_key(finding) for finding in result.findings if finding.severity == "problem")
    data = {"schema_version": 1,
            "problems": [dict(zip(FIELDS, key), count=count) for key, count in counts.items()]}
    try:
        if os.name == "nt" and ":" in args.output.name:
            raise ValueError("Choose a regular file.")
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, ensure_ascii=True, indent=2)
            stream.write("\n")
    except (OSError, ValueError) as error:
        print(f"BASELINE_ERROR  {error}", file=sys.stderr)
        return 2
    print(f"Saved {sum(counts.values())} existing problem(s).")
    return 0
