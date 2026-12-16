import difflib
import json
import re
import sys
from pathlib import Path, PurePosixPath


PROJECT = re.compile(r"[A-Za-z0-9_./ -]+")
COMMIT = re.compile(r"[a-f0-9]{40}")
WORKFLOW = ".github/workflows/review-pr.yml"


def add_command(commands):
    parser = commands.add_parser("init-ci", help="Generate configuration and preview the proposed PR workflow")
    parser.add_argument("repository", type=Path)
    parser.add_argument("--project", default=".")
    parser.add_argument("--tool-commit", required=True, help="Trusted full SHA in the public Fixture Doctor repo")
    parser.add_argument("--write-config", action="store_true", help="Create fixture-doctor.toml if absent")


def run_cli(args):
    source = PurePosixPath(args.project)
    if not PROJECT.fullmatch(args.project) or source.is_absolute() or ".." in source.parts or not COMMIT.fullmatch(args.tool_commit):
        print("INIT_ERROR  Use a repository-relative project path and full trusted SHA.", file=sys.stderr)
        return 2
    repository = args.repository.resolve()
    try:
        actual = (repository / source / "project.godot").resolve(strict=True)
        if not actual.is_relative_to(repository) or not actual.is_file():
            raise ValueError("Select an existing project inside the repository.")
        template = Path(__file__).with_name("data").joinpath("review-pr.yml").read_text(encoding="utf-8")
        template = template.replace("vars.FIXTURE_DOCTOR_COMMIT", f"vars.FIXTURE_DOCTOR_COMMIT || '{args.tool_commit}'")
        template = template.replace("vars.GODOT_PROJECT_DIR || '.'", f"vars.GODOT_PROJECT_DIR || '{source.as_posix()}'")
        current = repository / WORKFLOW
        if current.exists() and not current.resolve().is_relative_to(repository):
            raise ValueError("Workflow path is redirected outside the repository.")
        old = current.read_text(encoding="utf-8-sig") if current.is_file() else ""
        config = "projects = [" + json.dumps(source.as_posix()) + "]\n"
        if args.write_config:
            with (repository / "fixture-doctor.toml").open("x", encoding="utf-8", newline="\n") as file:
                file.write(config)
        print("# Proposed fixture-doctor.toml", file=sys.stderr)
        print(config, file=sys.stderr, end="")
        origin = "a/" + WORKFLOW if current.is_file() else "/dev/null"
        patch = "".join(difflib.unified_diff(old.splitlines(keepends=True),
                                         template.splitlines(keepends=True), origin, "b/" + WORKFLOW))
        sys.stdout.buffer.write(patch.encode("utf-8"))
    except (OSError, ValueError) as error:
        print(f"INIT_ERROR  {error}", file=sys.stderr)
        return 2
    return 0
