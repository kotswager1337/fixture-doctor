import argparse
import json
import sys
from pathlib import Path

from . import build_export, clone, desktop, review


def add_command(commands):
    parser = commands.add_parser("ci-profile", help="Run a static PR check or a trusted release pipeline")
    modes = parser.add_subparsers(dest="profile", required=True)
    pr = modes.add_parser("pr")
    pr.add_argument("project", type=Path)
    pr.add_argument("--base", required=True)
    pr.add_argument("--head", required=True)
    release = modes.add_parser("release")
    release.add_argument("project", type=Path)
    release.add_argument("--trusted", action="store_true", required=True)
    release.add_argument("--repository")
    release.add_argument("--ref")
    release.add_argument("--project-dir", default=".")
    release.add_argument("--clone-with-godot", action="store_true")
    release.add_argument("--godot", default="godot")
    release.add_argument("--preset")
    release.add_argument("--output", type=Path)
    release.add_argument("--desktop", type=Path)
    release.add_argument("--ready")
    release.add_argument("--timeout", type=int, default=180)


def run_cli(args):
    if args.profile == "release" and (bool(args.preset) != bool(args.output) or
        bool(args.desktop) != bool(args.ready) or (args.repository and not args.ref) or args.timeout <= 0):
        print("PROFILE_ERROR  Pair preset/output and desktop/ready, and pin a repository revision.", file=sys.stderr)
        return 2
    stages = {"review": {"status": "SKIPPED"}, "clone": {"status": "SKIPPED"},
              "export": {"status": "SKIPPED"}, "desktop": {"status": "SKIPPED"}}
    code = 0

    def execute(name, call):
        nonlocal code
        if code:
            stages[name]["reason"] = "previous_stage_failed"
            return
        report = call()
        code = report["exit_code"]
        stages[name] = {"status": ["PASS", "FAIL", "ERROR"][code], "report": report}

    if args.profile == "pr":
        execute("review", lambda: review.review(args.project, args.base, args.head))
    else:
        if args.repository:
            execute("clone", lambda: clone.verify(argparse.Namespace(
                repository=args.repository, ref=args.ref, project_dir=args.project_dir,
                run_godot=args.clone_with_godot, godot=args.godot if args.clone_with_godot else None,
                download_timeout=args.timeout, import_timeout=args.timeout, startup_timeout=args.timeout,
            )))
        if args.preset:
            execute("export", lambda: build_export.run_export(argparse.Namespace(
                project=args.project, preset=args.preset, mode="pack", output=args.output, entry=None,
                godot=args.godot, timeout=args.timeout,
            )))
        if args.desktop:
            execute("desktop", lambda: desktop.run_desktop(argparse.Namespace(
                executable=args.desktop, bundle=None, argument=["--headless"], ready=args.ready, timeout=args.timeout,
            )))
        if not (args.repository or args.preset or args.desktop):
            print("PROFILE_ERROR  Select at least one trusted release stage.", file=sys.stderr)
            return 2
    print(json.dumps({"schema_version": 1, "profile": args.profile, "stages": stages, "exit_code": code},
                     ensure_ascii=True, indent=2))
    return code
