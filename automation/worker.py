"""Development worker adapter for Fixture Doctor roadmaps.

The adapter invokes the installed OpenCode CLI with the configured model,
implementing one roadmap update per invocation. It never commits, pushes,
merges, tags, publishes or edits automation progress. The controller owns
scheduling, progress persistence, local verification and publication gates.

Exit codes:
  0  implementation completed and local verification passed (or dry-run ready)
  1  implementation, verification, or worker failure
  75 AI provider/model unavailable or usage limit reached; controller pauses
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from automation import controller  # noqa: E402

DEFAULT_MODEL = "opencode/deepseek-v4.1-flash-free"
PROVIDER_UNAVAILABLE_EXIT = 75
CONTROLLER_STATE_PATHS = controller.CONTROLLER_STATE_PATHS
CONTROLLER_LAUNCH_ENV = (
    "FIXTURE_DOCTOR_UPDATE_ID",
    "FIXTURE_DOCTOR_VERSION",
    "FIXTURE_DOCTOR_TITLE",
    "FIXTURE_DOCTOR_BRANCH",
    "FIXTURE_DOCTOR_RUN_ID",
)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
UNAVAILABLE_RE = re.compile(
    r"(quota|rate[ _-]?limit|usage limit|too many requests|insufficient[ _-]?(quota|balance|credits)|"
    r"model[^\n]{0,80}(not found|unavailable|not available)|provider[^\n]{0,80}(unavailable|disabled)|"
    r"\b(401|403|429)\b|capacity exceeded)",
    re.IGNORECASE,
)


def utc_now_iso() -> str:
    return controller.iso_utc(controller.utc_now())


def discover_opencode_cli(explicit: str | None = None) -> str | None:
    """Locate a real OpenCode CLI without inventing commands or paths."""
    candidates: list[str | None] = [explicit, os.environ.get("OPENCODE_CLI")]
    for name in ("opencode-cli", "opencode"):
        candidates.append(shutil.which(name))
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            root = Path(appdata) / "rune-opencode.stable" / "cli"
            candidates.extend(str(path) for path in sorted(root.glob("*/opencode-cli.exe"), reverse=True))
        local = os.environ.get("LOCALAPPDATA")
        if local:
            candidates.append(str(Path(local) / "Programs" / "@opencode-aidesktop" / "opencode-desktop.exe"))
    else:
        home = Path.home()
        candidates.extend(str(path) for path in sorted(home.glob(".cache/opencode/bin/*/opencode"), reverse=True))
        for relative in (".local/bin/opencode", "bin/opencode"):
            candidates.append(str(home / relative))
    for candidate in candidates:
        if not candidate:
            continue
        if Path(candidate).is_file():
            return str(Path(candidate))
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    return None


def cli_command(cli: str, *args: str) -> list[str]:
    """Build an OpenCode invocation, supporting .py test/wrapper CLIs."""
    path = Path(cli)
    if path.suffix.lower() in {".py", ".pyw"} and path.is_file():
        return [sys.executable, str(path), *args]
    return [cli, *args]


def clean_output(value: str) -> str:
    return ANSI_RE.sub("", value or "")


def cli_version(cli: str, cwd: Path) -> dict[str, Any]:
    result = controller.run_command(cli_command(cli, "--version"), cwd, 30, None)
    return {
        "ok": result.returncode == 0,
        "exit_code": result.returncode,
        "version": clean_output(result.stdout or result.stderr).strip(),
    }


def check_provider(cli: str | None, model: str, cwd: Path) -> dict[str, Any]:
    """Check that the CLI exists, runs, and lists the configured model."""
    if not cli:
        return {"available": False, "cli": None, "model": model,
                "detail": "OpenCode CLI was not found. Set worker_cli or OPENCODE_CLI."}
    version = cli_version(cli, cwd)
    if not version["ok"]:
        return {"available": False, "cli": cli, "model": model, "cli_version": version["version"],
                "detail": f"OpenCode CLI version check failed (exit {version['exit_code']})."}
    listed = controller.run_command(cli_command(cli, "models"), cwd, 90, None)
    if listed.returncode != 0:
        detail = clean_output(listed.stderr or listed.stdout).strip()[:300]
        return {"available": False, "cli": cli, "model": model, "cli_version": version["version"],
                "detail": f"Could not list OpenCode models (exit {listed.returncode}): {detail}"}
    lines = [line.strip() for line in clean_output(listed.stdout).splitlines()]
    if model not in lines:
        return {"available": False, "cli": cli, "model": model, "cli_version": version["version"],
                "detail": f"Configured model is not listed by the OpenCode CLI: {model}"}
    return {"available": True, "cli": cli, "model": model, "cli_version": version["version"],
            "detail": "OpenCode CLI and configured model are available."}


def controller_state_exemptions() -> frozenset[str]:
    """Controller-managed files that may be dirty before a controller-run worker."""
    if os.environ.get("FIXTURE_DOCTOR_RUN_ID") and os.environ.get("FIXTURE_DOCTOR_UPDATE_ID"):
        return frozenset(CONTROLLER_STATE_PATHS)
    return frozenset()


def file_fingerprints(root: Path, relative_paths: frozenset[str] | set[str]) -> dict[str, str | None]:
    digests: dict[str, str | None] = {}
    for relative in sorted(relative_paths):
        path = root / relative
        try:
            digests[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
        except FileNotFoundError:
            digests[relative] = None
    return digests


def git_snapshot(root: Path, ignored_paths: frozenset[str] | set[str] | None = None) -> dict[str, Any]:
    ignored = set(ignored_paths or ())
    status = controller.run_command(["git", "-C", str(root), "status", "--porcelain"], root, 60, None)
    head = controller.run_command(["git", "-C", str(root), "rev-parse", "HEAD"], root, 60, None)
    branch = controller.run_command(["git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD"], root, 60, None)
    changed: list[str] = []
    exempt: list[str] = []
    for line in status.stdout.splitlines():
        if len(line) > 3:
            entry = line[3:].strip().strip('"')
            if " -> " in entry:
                entry = entry.split(" -> ", 1)[1]
            if entry in ignored:
                exempt.append(entry)
            else:
                changed.append(entry)
    return {
        "clean": status.returncode == 0 and not changed,
        "status_exit": status.returncode,
        "changed_files": changed,
        "controller_state_changes": exempt,
        "head": head.stdout.strip() if head.returncode == 0 else None,
        "branch": branch.stdout.strip() if branch.returncode == 0 else None,
    }


def build_prompt(root: Path, update: dict[str, Any], branch: str, model: str) -> str:
    lines = [
        "You are the Fixture Doctor automated development worker.",
        f"Repository root: {root}",
        f"Branch: {branch}",
        f"Model: {model}",
        "",
        "Implement exactly one roadmap update in the current working tree.",
        "",
        f"Update ID: {update['id']:03d}",
        f"Version: {update['version']}",
        f"Category: {update['category']}",
        f"Priority: {update['priority']}",
        f"Title: {update['title']}",
        f"Objective: {update['objective']}",
        f"Problem: {update['problem']}",
        f"Improvement: {update['improvement']}",
        f"Affected files: {update['files']}",
        f"Dependencies: {update['dependencies']}",
        f"Plan: {update['plan']}",
        f"Risk: {update['risk']}",
        f"Tests: {update['tests']}",
        f"Acceptance: {update['acceptance']}",
        f"Rollback: {update['rollback']}",
        "",
        "Requirements:",
        "1. Inspect the repository and the current source/tests before editing.",
        "2. Implement the smallest coherent code change that satisfies this update and its acceptance criteria.",
        "3. Add or update regression tests covering success, failure, and platform-sensitive edge cases named above.",
        "4. Every roadmap update is a release candidate: follow its plan to bump __version__ in src/fixture_doctor/__init__.py, add a top CHANGELOG.md section headed with this version, and rewrite RELEASE_NOTES.md to start with '# Fixture Doctor v<version>' plus at least one '- ' bullet. Run 'python automation/check_release.py version <version>' before finishing.",
        "5. Preserve existing public CLI behavior, exit codes, report schemas, license files and unrelated code.",
        "6. Do not edit automation/roadmap.json, automation/ROADMAP.md, automation/config.json, automation/controller.py, automation/worker.py, automation/check_release.py, automation/update-progress.json, automation/UPDATE_HISTORY.md, automation/audit.log or automation/runs/.",
        "7. Do not commit, amend, rebase, reset, switch branches, stash, push, merge, tag, open pull requests, publish, release, install credentials, or enable publication.",
        "8. Run focused tests while developing. The worker adapter will run full local verification after you finish, and the controller will verify again.",
        "9. Finish with a concise summary of changed files, behavior, tests run and any limitation. Do not claim tests passed unless you observed them.",
        "10. If this update cannot be completed safely, stop without committing and explain the blocker.",
    ]
    return "\n".join(lines) + "\n"


def expand_check_command(command: list[str], root: Path,
                         update: dict[str, Any] | None = None) -> list[str]:
    if update is not None:
        return controller.expand_command(command, root=root, item=update)
    replacements = {
        "{python}": sys.executable,
        "{root}": str(root),
        "{src}": str(root / "src"),
    }
    expanded: list[str] = []
    for part in command:
        text = part
        for token, value in replacements.items():
            text = text.replace(token, value)
        expanded.append(text)
    return expanded


def expand_check_env(env: dict[str, str] | None, root: Path,
                     update: dict[str, Any] | None = None) -> dict[str, str] | None:
    if not env:
        return None
    if update is not None:
        return controller.expand_env(env, root=root, item=update)
    replacements = {"{root}": str(root), "{src}": str(root / "src")}
    expanded = {}
    for key, value in env.items():
        text = value
        for token, replacement in replacements.items():
            text = text.replace(token, replacement)
        expanded[key] = text
    return expanded


def safe_run_name(run_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", run_id).strip("-") or "worker"


def write_run_log(root: Path, run_id: str | None, name: str, text: str) -> str | None:
    if not run_id:
        return None
    directory = root / "automation" / "runs" / safe_run_name(run_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.log"
    path.write_text(text, encoding="utf-8", newline="\n")
    return path.relative_to(root).as_posix()


def run_local_verification(root: Path, config: controller.Config, run_id: str | None,
                           update: dict[str, Any] | None = None) -> tuple[bool, list[dict[str, Any]]]:
    checks: list[dict[str, Any]] = []
    passed = True
    for index, check in enumerate(config.verification, 1):
        command = expand_check_command(check["command"], root, update)
        env = expand_check_env(check.get("env"), root, update)
        started = time.monotonic()
        result = controller.run_command(
            command, root, int(check.get("timeout_seconds", 900)), env,
            unset_env=CONTROLLER_LAUNCH_ENV,
        )
        duration = round(time.monotonic() - started, 3)
        ok = result.returncode == 0
        passed = passed and ok
        log = write_run_log(
            root, run_id, f"{index:02d}-{check['name']}",
            f"$ {' '.join(command)}\n\n[exit {result.returncode}]\n\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}\n",
        )
        checks.append({
            "name": check["name"],
            "command": command,
            "exit_code": result.returncode,
            "status": "PASS" if ok else "FAIL",
            "duration_seconds": duration,
            "log": log,
        })
    return passed, checks


def write_result(root: Path, run_id: str | None, payload: dict[str, Any]) -> None:
    if not run_id:
        return
    directory = root / "automation" / "runs" / safe_run_name(run_id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "worker-result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n",
    )


def select_update(root: Path, requested_id: int | None) -> tuple[dict[str, Any], dict[str, Any]]:
    roadmap = controller.load_roadmap(root / "automation" / "roadmap.json")
    raw_id = requested_id
    if raw_id is None and os.environ.get("FIXTURE_DOCTOR_UPDATE_ID"):
        raw_id = int(os.environ["FIXTURE_DOCTOR_UPDATE_ID"])
    if raw_id is None:
        progress = root / "automation" / "update-progress.json"
        if progress.is_file():
            state = controller.load_json(progress)
            planned = min(
                (item for item in state.get("updates", []) if item.get("status") == "PLANNED"),
                key=lambda item: item["id"],
                default=None,
            )
            raw_id = planned["id"] if planned else None
        if raw_id is None:
            raw_id = 1
    for item in roadmap["updates"]:
        if item["id"] == raw_id:
            expected_version = os.environ.get("FIXTURE_DOCTOR_VERSION")
            if expected_version and expected_version != item["version"]:
                raise controller.ControllerError(
                    f"Worker environment version {expected_version} does not match roadmap update "
                    f"{item['id']:03d} version {item['version']}."
                )
            return roadmap, item
    raise controller.ControllerError(f"Roadmap update not found: {raw_id}")


def build_result(update: dict[str, Any], branch: str, model: str, provider: dict[str, Any], *,
                 status: str, exit_code: int, started_at: str, **fields: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": 1,
        "worker": "opencode-deepseek-worker",
        "status": status,
        "exit_code": exit_code,
        "dry_run": False,
        "update": {"id": update["id"], "version": update["version"], "title": update["title"]},
        "branch": branch,
        "model": model,
        "provider": provider,
        "started_at": started_at,
        "finished_at": utc_now_iso(),
    }
    payload.update(fields)
    return payload


def provider_failure_detail(text: str) -> str | None:
    cleaned = clean_output(text)
    match = UNAVAILABLE_RE.search(cleaned)
    if not match:
        return None
    start = max(0, match.start() - 80)
    end = min(len(cleaned), match.end() + 160)
    return cleaned[start:end].strip().replace("\n", " ")


def execute_worker(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[1]
    config_path = Path(args.config).resolve() if args.config else root / "automation" / "config.json"
    config = controller.load_config(config_path)
    started_at = utc_now_iso()
    run_id = os.environ.get("FIXTURE_DOCTOR_RUN_ID")

    if args.check_provider:
        model = args.model or config.worker_model
        cli = discover_opencode_cli(args.cli or config.worker_cli)
        provider = check_provider(cli, model, root)
        payload = {
            "schema_version": 1,
            "worker": "opencode-deepseek-worker",
            "status": "PROVIDER_AVAILABLE" if provider["available"] else "PROVIDER_UNAVAILABLE",
            "exit_code": 0 if provider["available"] else PROVIDER_UNAVAILABLE_EXIT,
            "dry_run": True,
            "provider": provider,
            "finished_at": utc_now_iso(),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if provider["available"] else PROVIDER_UNAVAILABLE_EXIT

    _, update = select_update(root, args.update)
    model = args.model or config.worker_model
    cli = discover_opencode_cli(args.cli or config.worker_cli)
    env_branch = os.environ.get("FIXTURE_DOCTOR_BRANCH")
    if args.branch:
        branch = args.branch
    elif env_branch:
        branch = env_branch
    else:
        branch = git_snapshot(root).get("branch") or controller.branch_name(update)
    timeout_seconds = args.timeout or min(6600, max(60, config.worker_timeout_seconds - 120))

    if args.dry_run:
        started_at = utc_now_iso()
        provider = check_provider(cli, model, root)
        prompt = build_prompt(root, update, branch, model)
        exemptions = controller_state_exemptions()
        snapshot_before = git_snapshot(root, exemptions)
        ready = provider["available"] and snapshot_before["clean"]
        payload = build_result(
            update, branch, model, provider,
            status="DRY_RUN_READY" if ready else "DRY_RUN_BLOCKED",
            exit_code=0 if ready else 1, started_at=started_at, dry_run=True,
            would_invoke=cli_command(cli, "run", "--model", model, "--format", "json", "--auto", "--archived") if cli else None,
            prompt_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            prompt_characters=len(prompt),
            working_tree=snapshot_before,
            changed_files=[],
            verification={"passed": None, "checks": []},
            error=None if ready else (
                provider["detail"] if not provider["available"] else "Working tree is not clean."
            ),
        )
        write_result(root, run_id, payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if payload["status"] == "DRY_RUN_BLOCKED" else 0

    provider = check_provider(cli, model, root)
    exemptions = controller_state_exemptions()
    state_before = file_fingerprints(root, exemptions)
    snapshot_before = git_snapshot(root, exemptions)
    if not provider["available"]:
        payload = build_result(
            update, branch, model, provider, status="PROVIDER_UNAVAILABLE",
            exit_code=PROVIDER_UNAVAILABLE_EXIT, started_at=started_at,
            working_tree=snapshot_before, changed_files=[], verification={"passed": None, "checks": []},
            error=provider["detail"], provider_unavailable=True,
        )
        write_result(root, run_id, payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return PROVIDER_UNAVAILABLE_EXIT
    if not snapshot_before["clean"]:
        payload = build_result(
            update, branch, model, provider, status="WORKTREE_NOT_CLEAN", exit_code=1,
            started_at=started_at, working_tree=snapshot_before,
            changed_files=snapshot_before["changed_files"],
            verification={"passed": None, "checks": []},
            error="Working tree must be clean before the worker starts; no changes were made.",
            provider_unavailable=False,
        )
        write_result(root, run_id, payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1

    prompt = build_prompt(root, update, branch, model)
    command = cli_command(
        cli, "run", *("--model", model, "--format", "json", "--auto", "--archived",
                     "--title", f"Fixture Doctor update {update['id']:03d} v{update['version']}", prompt),
    )
    ai_result = controller.run_command(command, root, timeout_seconds, None)
    ai_log = write_run_log(
        root, run_id, "opencode",
        f"$ {cli} run --model {model} --format json --auto --archived --title "
        f"\"Fixture Doctor update {update['id']:03d} v{update['version']}\"\n\n[exit {ai_result.returncode}]\n\n"
        f"--- stdout ---\n{ai_result.stdout}\n--- stderr ---\n{ai_result.stderr}\n",
    )
    snapshot_after = git_snapshot(root, exemptions)
    combined_output = f"{ai_result.stdout}\n{ai_result.stderr}"
    unavailable_detail = provider_failure_detail(combined_output) if ai_result.returncode != 0 else None
    if ai_result.returncode == PROVIDER_UNAVAILABLE_EXIT or unavailable_detail:
        payload = build_result(
            update, branch, model, provider, status="PROVIDER_UNAVAILABLE",
            exit_code=PROVIDER_UNAVAILABLE_EXIT, started_at=started_at,
            ai_exit_code=ai_result.returncode, ai_log=ai_log,
            working_tree=snapshot_after, changed_files=snapshot_after["changed_files"],
            verification={"passed": None, "checks": []},
            error=unavailable_detail or f"Provider exited with code {ai_result.returncode}.",
            provider_unavailable=True,
        )
        write_result(root, run_id, payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return PROVIDER_UNAVAILABLE_EXIT
    if ai_result.returncode != 0:
        payload = build_result(
            update, branch, model, provider, status="AI_INVOCATION_FAILED", exit_code=1,
            started_at=started_at, ai_exit_code=ai_result.returncode, ai_log=ai_log,
            working_tree=snapshot_after, changed_files=snapshot_after["changed_files"],
            verification={"passed": None, "checks": []},
            error=f"OpenCode worker invocation exited with code {ai_result.returncode}.",
            provider_unavailable=False,
        )
        write_result(root, run_id, payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1
    if snapshot_after["head"] != snapshot_before["head"]:
        payload = build_result(
            update, branch, model, provider, status="UNEXPECTED_COMMIT", exit_code=1,
            started_at=started_at, ai_exit_code=ai_result.returncode, ai_log=ai_log,
            working_tree=snapshot_after, changed_files=snapshot_after["changed_files"],
            verification={"passed": None, "checks": []},
            error="The AI worker changed Git HEAD, which is forbidden. The controller did not publish anything.",
            provider_unavailable=False,
        )
        write_result(root, run_id, payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1
    if file_fingerprints(root, exemptions) != state_before:
        payload = build_result(
            update, branch, model, provider, status="CONTROLLER_STATE_MODIFIED", exit_code=1,
            started_at=started_at, ai_exit_code=ai_result.returncode, ai_log=ai_log,
            working_tree=snapshot_after, changed_files=snapshot_after["changed_files"],
            verification={"passed": None, "checks": []},
            error="The AI worker modified controller-managed progress/history files, which is forbidden.",
            provider_unavailable=False,
        )
        write_result(root, run_id, payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1
    if not snapshot_after["changed_files"]:
        payload = build_result(
            update, branch, model, provider, status="NO_SOURCE_CHANGES", exit_code=1,
            started_at=started_at, ai_exit_code=ai_result.returncode, ai_log=ai_log,
            working_tree=snapshot_after, changed_files=[],
            verification={"passed": None, "checks": []},
            error="The AI worker exited successfully but changed no files; the update is not verified.",
            provider_unavailable=False,
        )
        write_result(root, run_id, payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1

    passed, checks = run_local_verification(root, config, run_id, update)
    snapshot_final = git_snapshot(root, exemptions)
    if passed and file_fingerprints(root, exemptions) != state_before:
        passed = False
        error = "Controller-managed progress/history files changed during worker execution."
    else:
        error = None if passed else "One or more local verification checks failed in the worker."
    payload = build_result(
        update, branch, model, provider,
        status="IMPLEMENTED_LOCAL_VERIFICATION_PASSED" if passed else "LOCAL_VERIFICATION_FAILED",
        exit_code=0 if passed else 1, started_at=started_at,
        ai_exit_code=ai_result.returncode, ai_log=ai_log,
        working_tree=snapshot_final, changed_files=snapshot_final["changed_files"],
        verification={"passed": passed, "checks": checks},
        error=error,
        provider_unavailable=False,
    )
    write_result(root, run_id, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if passed else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fixture Doctor OpenCode development worker")
    parser.add_argument("--root", type=Path, help="Repository root (default: parent of automation/)")
    parser.add_argument("--config", type=Path, help="Controller configuration file")
    parser.add_argument("--update", type=int, help="Roadmap update id (default: FIXTURE_DOCTOR_UPDATE_ID or next PLANNED)")
    parser.add_argument("--model", help="OpenCode provider/model identifier")
    parser.add_argument("--cli", help="OpenCode CLI path or command")
    parser.add_argument("--branch", help="Branch name for structured reporting")
    parser.add_argument("--timeout", type=int, help="AI invocation timeout in seconds")
    parser.add_argument("--dry-run", action="store_true", help="Validate provider and prepare prompt without invoking AI")
    parser.add_argument("--check-provider", action="store_true", help="Check CLI and configured model availability")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return execute_worker(args)
    except controller.ControllerError as error:
        payload = {
            "schema_version": 1,
            "worker": "opencode-deepseek-worker",
            "status": "ERROR",
            "exit_code": 1,
            "error": str(error),
            "finished_at": utc_now_iso(),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1
    except Exception as error:  # noqa: BLE001 - structured failure for scheduled runs
        payload = {
            "schema_version": 1,
            "worker": "opencode-deepseek-worker",
            "status": "ERROR",
            "exit_code": 1,
            "error": f"{type(error).__name__}: {error}",
            "finished_at": utc_now_iso(),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
