import hashlib
import json
import re
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from .clone import VerificationError, decode, engine_errors, engine_version, execute
from .scan import redirected


def raise_walk_error(error):
    raise error


def copy_project(source, target):
    if any(redirected(path.lstat()) for path in (source, *source.parents)):
        raise ValueError("Choose a project path without redirections.")
    for directory, subdirs, files in os.walk(source, onerror=raise_walk_error):
        here = Path(directory)
        subdirs[:] = [name for name in subdirs if name not in {".git", ".godot"}]
        for name in subdirs + files:
            info = (here / name).lstat()
            if redirected(info) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise ValueError(f"Cannot copy redirected or special project path {name!r}.")
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(".git", ".godot"))


def run_export(args):
    result = {"schema_version": 1, "preset": args.preset, "mode": args.mode, "status": "ERROR",
              "reason": None, "godot_version": None, "diagnostics": [], "exit_code": 2,
              "steps": {stage: "skipped" for stage in ("copy", "engine", "export", "hash", "write")}}
    commit = getattr(args, "source_commit", None)
    if commit is not None and not re.fullmatch(r"[a-f0-9]{40}", commit):
        return {**result, "reason": "invalid_source_commit_claim"}
    source = Path(os.path.abspath(args.project))
    destination = Path(os.path.abspath(args.output))
    if args.timeout <= 0 or not args.preset.strip() or args.preset.startswith("-"):
        return {**result, "reason": "invalid_arguments"}
    if args.mode == "pack" and destination.suffix.lower() not in {".zip", ".pck"}:
        return {**result, "reason": "use_zip_or_pck"}
    if args.mode == "debug" and not args.entry:
        return {**result, "reason": "debug_requires_entry"}
    if args.entry and (Path(args.entry).name != args.entry or args.entry in {".", ".."} or ":" in args.entry):
        return {**result, "reason": "entry_must_be_filename"}
    if destination.exists() or destination.is_symlink() or not destination.parent.is_dir():
        return {**result, "reason": "choose_new_destination"}
    try:
        if not (source / "project.godot").is_file() or not (source / "export_presets.cfg").is_file():
            raise ValueError("A Godot project and export_presets.cfg are required.")
        with tempfile.TemporaryDirectory(prefix="fixture-doctor-export-") as directory:
            scratch = Path(directory).resolve()
            project = scratch / "project"
            copy_project(source, project)
            result["steps"]["copy"] = "passed"
            try:
                editor, result["godot_version"] = engine_version(args.godot, scratch)
                result["steps"]["engine"] = "passed"
            except (VerificationError, OSError, subprocess.TimeoutExpired) as error:
                return {**result, "reason": "engine_unavailable", "diagnostics": [str(error)]}
            outputs = scratch / "outputs"
            outputs.mkdir()
            built = outputs / (args.entry if args.mode == "debug" else destination.name)
            flag = "--export-pack" if args.mode == "pack" else "--export-debug"
            try:
                process = execute([editor, "--headless", "--language", "en", "--path", str(project), flag, args.preset, str(built)],
                                  project, args.timeout)
            except subprocess.TimeoutExpired as error:
                return {**result, "reason": "timeout",
                        "diagnostics": decode((error.output or b"") + (error.stderr or b"")).splitlines()[-30:]}
            diagnostics = engine_errors(process.stdout, process.stderr)
            combined = decode(process.stdout + b"\n" + process.stderr)
            result["engine_exit_code"] = process.returncode
            if process.returncode or diagnostics or not built.is_file():
                lower = combined.casefold()
                # Godot's localized editor can omit English wording.
                expected_template_path = "/export_templates/" in lower.replace("\\", "/")
                missing_template = expected_template_path or ("template" in lower and any(term in lower for term in (
                    "not found", "no export template", "missing template", "template not installed", "no templates"
                )))
                return {**result, "reason": "missing_template" if missing_template else "project_or_preset_error",
                        "diagnostics": diagnostics or combined.splitlines()[-30:], "status": "FAIL", "exit_code": 1}
            result["steps"]["export"] = "passed"
            files = [built] if args.mode == "pack" else sorted(outputs.iterdir())
            artifacts = []
            for item in files:
                if redirected(item.lstat()) or not item.is_file():
                    raise ValueError("Export produced an unsupported output entry.")
                with item.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                artifacts.append({"path": item.name, "size": item.stat().st_size, "sha256": digest})
            result["steps"]["hash"] = "passed"
            if args.mode == "pack":
                with built.open("rb") as stream, destination.open("xb") as target:
                    shutil.copyfileobj(stream, target)
            else:
                destination.mkdir()
                try:
                    for item in files:
                        shutil.copyfile(item, destination / item.name)
                except (OSError, ValueError):
                    shutil.rmtree(destination)
                    raise
            result["steps"]["write"] = "passed"
            return {**result, "status": "PASS", "exit_code": 0, "output": destination.name,
                    "artifacts": artifacts, "source_commit_claim": commit,
                    "source_commit_verification": "metadata_claim_only" if commit else "unavailable"}
    except (OSError, ValueError) as error:
        return {**result, "reason": "project_or_destination_error", "diagnostics": [str(error)]}


def add_command(commands):
    parser = commands.add_parser("build-export", help="Export a trusted project in a temporary copy")
    parser.add_argument("project", type=Path)
    parser.add_argument("--preset", required=True)
    parser.add_argument("--source-commit", help="Record a full Git commit as an owner-supplied claim")
    parser.add_argument("--godot", required=True, help="Trusted Godot editor executable")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", choices=("pack", "debug"), default="pack")
    parser.add_argument("--entry", help="Output filename for a debug export, such as game.exe or index.html")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--trusted", action="store_true", required=True,
                        help="Acknowledge this trusted project can execute code during export")


def run_cli(args):
    report = run_export(args)
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return report["exit_code"]
