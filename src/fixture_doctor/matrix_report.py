import json
import sys
from pathlib import Path


def aggregate(manifest, *, details=False):
    specification = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(specification, list) or not specification:
        raise ValueError("Expected a nonempty array of matrix jobs.")
    ids = set()
    jobs = []
    for item in specification:
        fields = ("id", "platform", "godot", "report")
        if not isinstance(item, dict) or set(item) != set(fields) or any(
            not isinstance(item[field], str) or not item[field].strip() for field in fields
        ):
            raise ValueError("Each job needs id, platform, godot and a report path.")
        if item["id"] in ids:
            raise ValueError(f"Duplicate matrix job {item['id']!r}.")
        ids.add(item["id"])
        job = {**item}
        path = manifest.parent / item["report"]
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            value = data.get("exit_code") if isinstance(data, dict) else None
            if type(value) is not int or value not in (0, 1, 2):
                raise ValueError("Unknown report result")
            job.update(exit_code=value, status=["PASS", "FAIL", "ERROR"][value])
            if details:
                job["evidence"] = {key: data[key] for key in ("reason", "preset", "godot_version", "browser_version")
                                   if key in data}
        except FileNotFoundError:
            job.update(exit_code=2, status="MISSING")
        except (OSError, ValueError):
            job.update(exit_code=2, status="INVALID")
        jobs.append(job)
    code = max(job["exit_code"] for job in jobs)
    counts = dict.fromkeys(("PASS", "FAIL", "ERROR", "MISSING", "INVALID"), 0)
    for job in jobs:
        counts[job["status"]] += 1
    return {"schema_version": 1, "jobs": jobs, "counts": counts, "complete": code != 2, "exit_code": code}


def add_command(commands):
    parser = commands.add_parser("matrix-report", help="Aggregate reports for explicitly expected CI jobs")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--details", action="store_true", help="Include reported readiness evidence in JSON")
    parser.add_argument("--format", choices=("json", "text"), default="json")


def run_cli(args):
    try:
        report = aggregate(args.manifest, details=args.details)
    except (OSError, ValueError) as error:
        print(f"MATRIX_ERROR  {error}", file=sys.stderr)
        return 2
    if args.format == "text":
        print(" | ".join(f"{key}: {value}" for key, value in report["counts"].items()))
        for job in report["jobs"]:
            print(f"{job['status']} {job['id']!r} ({job['platform']!r}, Godot {job['godot']!r}) {job['report']!r}")
    else:
        print(json.dumps(report, ensure_ascii=True, indent=2))
    return report["exit_code"]
