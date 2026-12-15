import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .scan import scan


def print_text(result, status, counts):
    for item in result.findings:
        print(f"{item.code}  {item.source}:{item.line}")
        if item.reference:
            print(f"  Reference: {item.reference}")
        if item.found:
            print(f"  Found:     {item.found}")
        print(f"  Hint:      {item.hint}")
    if not result.references_checked:
        print("No supported resource references were found.")
    print(f"{status}  {counts['files_scanned']} files scanned, "
          f"{counts['references_checked']} references checked, "
          f"{counts['problems']} problems, {counts['out_of_scope']} out of scope.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check portability of a Godot 4 demo.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="Scan a Godot project directory")
    check.add_argument("project", type=Path)
    check.add_argument("--report", type=Path, help="Write a JSON report to a new file")
    check.add_argument("--format", choices=("text", "json"), default="text",
                       help="Choose the standard output format (default: text)")
    args = parser.parse_args(argv)

    result = scan(Path(os.path.abspath(args.project)))
    status = {0: "PASS", 1: "FAIL", 2: "ERROR"}[result.exit_code]
    counts = {
        "files_scanned": result.files_scanned,
        "references_checked": result.references_checked,
        "problems": sum(item.severity != "scope" for item in result.findings),
        "out_of_scope": sum(item.severity == "scope" for item in result.findings),
    }
    if args.format == "json" or args.report is not None:
        report = {
            "schema_version": 1,
            "tool_version": __version__,
            "status": status,
            "exit_code": result.exit_code,
            "counts": counts,
            "scope": {
                "engine": "Godot 4",
                "resource_headers": [".tscn", ".tres"],
                "project_settings": ["application/run/main_scene", "application/config/icon", "autoload/*"],
                "excluded_directories": [".git", ".godot"],
                "follows_redirections": False,
            },
            "findings": [asdict(item) for item in result.findings],
        }
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        print_text(result, status, counts)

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

    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
