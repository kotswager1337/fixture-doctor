import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from . import __version__, baseline, cache, clone, export, fixes, graph, local, projects, review, rules, shards, html_report, init_ci, verify_artifact, matrix_report, sarif, profile, web, desktop, pack, build_export
from .scan import SCOPE, scan


def print_text(result, status, counts):
    for item in result.findings:
        print(f"{item.code}  {item.source}:{item.line} [{item.certainty}]")
        if item.reference:
            print(f"  Reference: {item.reference}")
        if item.reference_type:
            print(f"  Type:      {item.reference_type}")
        if item.found:
            print(f"  Found:     {item.found}")
        print(f"  Hint:      {item.hint}")
    for item in result.uid_checks:
        print(f"UID {item['status']}  {item['source']}:{item['line']}  {item['uid']}  {item['path']}")
    print_summary(status, counts)


def print_summary(status, counts):
    if not counts["references_checked"]:
        print("No supported resource references were found.")
    print(f"{status}  {counts['files_scanned']} files scanned, "
          f"{counts['references_checked']} references checked, "
          f"{counts['problems']} problems, {counts['out_of_scope']} out of scope.")


def escape_annotation(value, *, property_value=False):
    value = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if property_value:
        value = value.replace(":", "%3A").replace(",", "%2C")
    return value


def print_annotations(result, root, status, counts, limit=None, policy=None):
    workspace = Path(os.path.abspath(os.environ.get("GITHUB_WORKSPACE") or os.getcwd()))
    for index, item in enumerate(result.findings[:limit]):
        effective = policy[index]["effective_level"] if policy is not None and index in policy else None
        level = {"off": "notice", "warning": "warning"}.get(
            effective, "notice" if item.severity == "scope" else "error"
        )
        source = root / item.source
        fields = f"title={item.code}"
        message = item.hint
        if source.is_relative_to(workspace):
            file = escape_annotation(source.relative_to(workspace).as_posix(), property_value=True)
            fields = f"file={file},line={item.line},{fields}"
        else:
            message = f"{item.source}:{item.line} {message}"
        print(f"::{level} {fields}::{escape_annotation(message)}")
    if limit is not None and len(result.findings) > limit:
        print(f"{len(result.findings) - limit} annotations omitted.")
    print_summary(status, counts)


def main(argv=None):
    arguments = (sys.argv[1:] if argv is None else argv)
    if (not arguments and sys.stdout.isatty()) or arguments == ["--guide"]:
        print("Quick start\n\n1. Run fixture-doctor check examples/pass.\n2. Try examples/fail to see resource diagnostics.\n3. Use fixture-doctor check examples/pass --format github for CI output.")
        return 0
    parser = argparse.ArgumentParser(description="Check portability of a Godot 4 demo.")
    parser.epilog = "Run --guide for a short walkthrough."
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="Scan a Godot project directory")
    check.add_argument("project", type=Path)
    check.add_argument("--cache", type=Path, help="Reuse static declarations in an explicit local cache")
    check.add_argument("--rules", type=Path, help="Apply a TOML rule configuration")
    check.add_argument("--baseline", type=Path, help="Allow known problems from this file")
    check.add_argument("--report", type=Path, help="Write a JSON report to a new file")
    check.add_argument("--format", choices=("text", "json", "github"), default="text",
                       help="Choose the standard output format (default: text)")
    check.add_argument("--summary-only", action="store_true", help="Print aggregate counts only")
    check.add_argument("--group-by-code", action="store_true", help="Include finding counts by code in JSON")
    check.add_argument("--fail-on-scope", action="store_true", help="Fail if references were outside static analysis scope")
    check.add_argument("--annotations-limit", type=int, help="Limit GitHub annotations without changing the result")
    check.add_argument("--markdown-summary", type=Path, help="Create a new Markdown summary file")
    clone.add_command(commands)
    graph.add_command(commands)
    baseline.add_command(commands)
    projects.add_command(commands)
    local.add_command(commands)
    export.add_command(commands)
    fixes.add_command(commands)
    review.add_command(commands)
    rules.add_command(commands)
    shards.add_command(commands)
    html_report.add_command(commands)
    from . import history, imports, project_policy

    history.add_command(commands)
    imports.add_command(commands)
    project_policy.add_command(commands)
    init_ci.add_command(commands)
    verify_artifact.add_command(commands)
    matrix_report.add_command(commands)
    sarif.add_command(commands)
    profile.add_command(commands)
    web.add_command(commands)
    desktop.add_command(commands)
    pack.add_command(commands)
    pack.add_compare_command(commands)
    pack.add_policy_command(commands)
    build_export.add_command(commands)
    schema = commands.add_parser("report-schema", help="Print the JSON Schema for a report format")
    schema.add_argument("kind", choices=("check", "review-pr", "dependents"))
    args = parser.parse_args(argv)
    if args.command == "report-schema":
        from importlib.resources import files

        print(files("fixture_doctor").joinpath("data", f"{args.kind}-v{1 if args.kind == 'dependents' else 4}.schema.json").read_text(encoding="utf-8"), end="")
        return 0
    if args.command == "verify-clone":
        return clone.run_cli(args)
    if args.command == "verify-fix":
        return fixes.verify_cli(args)
    if args.command == "apply-fix":
        return fixes.apply_cli(args)
    if args.command == "suggest-fixes":
        return fixes.run_cli(args)
    if args.command == "check-export":
        return export.run_cli(args)
    if args.command == "compare-local":
        return local.run_cli(args)
    if args.command == "check-all":
        return projects.run_cli(args)
    if args.command == "compare-baselines":
        return baseline.compare_cli(args)
    if args.command == "baseline":
        return baseline.run_cli(args, scan)
    if args.command == "compare-dependencies":
        return graph.compare_cli(args)
    if args.command == "dependents":
        return graph.run_cli(args, scan)
    if args.command == "build-export":
        return build_export.run_cli(args)
    if args.command == "check-pack":
        return pack.run_policy(args)
    if args.command == "compare-packs":
        return pack.run_compare(args)
    if args.command == "inspect-pack":
        return pack.run_cli(args)
    if args.command == "test-desktop":
        return desktop.run_cli(args)
    if args.command == "test-web":
        return web.run_cli(args)
    if args.command == "ci-profile":
        return profile.run_cli(args)
    if args.command == "sarif":
        return sarif.run_cli(args)
    if args.command == "matrix-report":
        return matrix_report.run_cli(args)
    if args.command == "verify-artifact":
        return verify_artifact.run_cli(args)
    if args.command == "report-history":
        return history.run_cli(args)
    if args.command == "check-policy":
        return project_policy.run_cli(args)
    if args.command == "compare-imports":
        return imports.compare_cli(args)
    if args.command == "inspect-imports":
        return imports.run_cli(args)
    if args.command == "init-ci":
        return init_ci.run_cli(args)
    if args.command == "html-report":
        return html_report.run_cli(args)
    if args.command == "merge-shards":
        return shards.run_cli(args)
    if args.command == "explain":
        return rules.run_cli(args)
    if args.command == "review-pr":
        return review.run_cli(args, escape_annotation)

    if args.summary_only and args.format != "text":
        parser.error("--summary-only requires --format text")
    if args.group_by_code and args.format != "json" and args.report is None:
        parser.error("--group-by-code requires JSON output or --report")
    if args.annotations_limit is not None and (args.annotations_limit < 0 or args.format != "github"):
        parser.error("--annotations-limit requires GitHub output and a nonnegative integer")
    root = Path(os.path.abspath(args.project))
    store = None
    try:
        if args.cache is not None:
            options = [hashlib.sha256(path.read_bytes()).hexdigest() if path else None
                       for path in (args.rules, args.baseline)]
            store = cache.Cache(args.cache, root, options)
        result = scan(root, parse_cache=store)
        if store is not None and result.exit_code != 2:
            store.save()
    except (OSError, ValueError) as error:
        print(f"CACHE_ERROR  {error}", file=sys.stderr)
        return 2
    exit_code = result.exit_code
    comparison = None
    if args.baseline is not None:
        try:
            comparison = baseline.classify(result.findings, baseline.read_baseline(args.baseline))
        except (OSError, ValueError) as error:
            print(f"BASELINE_ERROR  {error}", file=sys.stderr)
            return 2
        if exit_code != 2:
            exit_code = int(bool(comparison["new"]))
    policy = None
    if args.rules is not None:
        try:
            config = rules.load(args.rules)
        except (OSError, ValueError) as error:
            print(f"RULES_ERROR  {error}", file=sys.stderr)
            return 2
        policy = {
            index: rules.explain(config, item.code, item.source)
            for index, item in enumerate(result.findings) if item.severity == "problem"
        }
        active = {index for index, entry in policy.items() if entry["effective_level"] == "error"}
        if comparison is not None:
            active.intersection_update(entry["finding_index"] for entry in comparison["entries"]
                                       if entry["status"] == "new")
        if exit_code != 2:
            exit_code = int(bool(active))
    if args.fail_on_scope and exit_code == 0 and any(item.severity == "scope" for item in result.findings):
        exit_code = 1
    status = {0: "PASS", 1: "FAIL", 2: "ERROR"}[exit_code]
    counts = {
        "files_scanned": result.files_scanned,
        "references_checked": result.references_checked,
        "problems": sum(item.severity != "scope" for item in result.findings),
        "out_of_scope": sum(item.severity == "scope" for item in result.findings),
    }
    if args.format == "json" or args.report is not None:
        report = {
            "schema_version": 4,
            "tool_version": __version__,
            "status": status,
            "exit_code": exit_code,
            "counts": counts,
            "scope": SCOPE,
            "findings": [asdict(item) for item in result.findings],
            "uid_checks": result.uid_checks,
        }
        if store is not None:
            report["incremental_cache"] = {"hits": store.hits, "misses": store.misses}
        if comparison is not None:
            report["baseline"] = comparison
        if policy is not None:
            report["rule_decisions"] = [{"finding_index": index, **entry} for index, entry in policy.items()]
    if args.group_by_code:
        report["finding_codes"] = dict(sorted(Counter(item.code for item in result.findings).items()))
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=True, indent=2))
    elif args.format == "github":
        print_annotations(result, root, status, counts, args.annotations_limit, policy)
    elif args.summary_only:
        print_summary(status, counts)
    else:
        print_text(result, status, counts)

    if comparison is not None and args.format != "json":
        print(f"Baseline: {comparison['existing']} existing, {comparison['new']} new.")
        for item in comparison["entries"]:
            print(f"{item['status'].upper()}  {item['source']}:{item['line']}  {item['code']}")

    if args.report is not None:
        try:
            if os.name == "nt" and ":" in args.report.name:
                print("REPORT_ERROR  Choose a regular file, without an alternate data stream.", file=sys.stderr)
                return 2
            args.report.parent.mkdir(parents=True, exist_ok=True)
            # Exclusive creation also rejects symlinks, hardlinks and case aliases of existing files.
            with args.report.open("x", encoding="utf-8", newline="\n") as stream:
                json.dump(report, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
        except FileExistsError:
            print("REPORT_ERROR  Choose a new report path. The destination already exists.", file=sys.stderr)
            return 2
        except OSError as error:
            print(f"REPORT_ERROR  {error.strerror or 'Could not write the report.'}", file=sys.stderr)
            return 2

    if args.markdown_summary is not None:
        try:
            if os.name == "nt" and ":" in args.markdown_summary.name:
                raise OSError("Choose a regular file, without an alternate data stream.")
            with args.markdown_summary.open("x", encoding="utf-8") as stream:
                stream.write(f"# Fixture Doctor summary\n\n**{status}**\n\n")
                for name, count in counts.items():
                    stream.write(f"- {name.replace('_', ' ')}: {count}\n")
        except OSError as error:
            print(f"SUMMARY_ERROR  {error.strerror or 'Choose a new writable summary path.'}", file=sys.stderr)
            return 2

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
