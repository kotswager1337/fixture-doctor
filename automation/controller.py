"""Persistent development controller for Fixture Doctor.

The controller is intentionally independent from the existing publishing queue.
It schedules one coherent update attempt per random interval inside a daily
active window, verifies candidates locally, and only then (if publication is
explicitly enabled and no publication blockers exist) pushes a branch, opens a
pull request and waits for required GitHub checks.

Nothing in this module configures or publishes secrets. The GitHub CLI owns
authentication; commands inherit the user's existing credential setup.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import random
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

STATUSES = (
    "PLANNED",
    "IN_PROGRESS",
    "IMPLEMENTED",
    "LOCAL_TESTS_PASSED",
    "PUSHED",
    "CI_PASSED",
    "AWAITING_REVIEW",
    "MERGED",
    "POST_RELEASE_VERIFIED",
    "FAILED",
    "ROLLED_BACK",
)
PROVIDER_UNAVAILABLE_EXIT = 75
PROVIDER_PAUSED_EXIT = 6
PUBLICATION_FAILED_EXIT = 7
SUCCESS_STATUSES = {
    "LOCAL_TESTS_PASSED",
    "PUSHED",
    "CI_PASSED",
    "AWAITING_REVIEW",
    "MERGED",
    "POST_RELEASE_VERIFIED",
}
REVIEW_STATUSES = {"AWAITING_REVIEW", "CI_PASSED"}
TRANSITIONS = {
    "PLANNED": {"IN_PROGRESS", "FAILED"},
    "IN_PROGRESS": {"IMPLEMENTED", "LOCAL_TESTS_PASSED", "FAILED", "PLANNED"},
    "IMPLEMENTED": {"LOCAL_TESTS_PASSED", "FAILED"},
    "LOCAL_TESTS_PASSED": {"PUSHED", "FAILED"},
    "PUSHED": {"AWAITING_REVIEW", "FAILED"},
    "AWAITING_REVIEW": {"CI_PASSED", "FAILED"},
    "CI_PASSED": {"MERGED", "FAILED"},
    "MERGED": {"POST_RELEASE_VERIFIED", "FAILED", "ROLLED_BACK"},
    "FAILED": {"PLANNED", "IN_PROGRESS", "LOCAL_TESTS_PASSED", "ROLLED_BACK"},
    "POST_RELEASE_VERIFIED": set(),
    "ROLLED_BACK": set(),
}
DEFAULT_CONFIG_PATH = "automation/config.json"
STATE_FILENAME = "update-progress.json"
ROADMAP_FILENAME = "roadmap.json"
HISTORY_FILENAME = "UPDATE_HISTORY.md"
CONTROLLER_STATE_PATHS = (
    f"automation/{STATE_FILENAME}",
    f"automation/{HISTORY_FILENAME}",
)
SECRET_PATTERNS = (
    re.compile(rb"gh[pousr]_[A-Za-z0-9]{25,}"),
    re.compile(rb"github_pat_[A-Za-z0-9_]{40,}"),
    re.compile(rb"-----BEGIN (?:OPENSSH |RSA |EC |DSA )?PRIVATE KEY-----"),
)
REQUIRED_UPDATE_FIELDS = (
    "id", "version", "category", "priority", "title", "objective", "problem",
    "improvement", "files", "dependencies", "plan", "risk", "tests", "acceptance",
    "rollback",
)


class ControllerError(Exception):
    """A safe, user-facing controller failure."""


@dataclass
class CommandResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""


def decode_bytes(value: bytes | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def run_command(command: list[str], cwd: Path | str, timeout: int | float | None,
                env: dict[str, str] | None = None, *, unset_env: tuple[str, ...] = ()) -> CommandResult:
    """Run a child process without a shell and with bounded output/time."""
    child_env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GH_PROMPT_DISABLED": "1",
        "NO_COLOR": "1",
    }
    for key in unset_env:
        child_env.pop(key, None)
    if env:
        child_env.update({str(key): str(value) for key, value in env.items()})
    try:
        completed = subprocess.run(
            list(command), cwd=str(cwd), env=child_env, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        return CommandResult(completed.returncode, completed.stdout, completed.stderr)
    except subprocess.TimeoutExpired as error:
        return CommandResult(124, decode_bytes(error.stdout),
                             f"Timed out after {timeout} seconds.")
    except OSError as error:
        return CommandResult(127, "", str(error))


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def pid_alive(pid: int) -> bool:
    """Best-effort process liveness check for controller lock recovery."""
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            process = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if not process:
                return False
            try:
                code = ctypes.c_ulong(0)
                if ctypes.windll.kernel32.GetExitCodeProcess(process, ctypes.byref(code)) and code.value == 259:
                    return True
                return False
            finally:
                ctypes.windll.kernel32.CloseHandle(process)
        except (AttributeError, OSError, ValueError):
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def parse_github_slug(remote_url: str) -> str:
    match = re.search(r"github\.com[:/]+([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$", remote_url.strip())
    if not match:
        raise ControllerError("Could not determine GitHub owner/repository from the configured remote.")
    return f"{match.group(1)}/{match.group(2)}"


def parse_required_checks(data: dict[str, Any]) -> dict[str, Any]:
    """Extract branch-protection gates from the GitHub protection API response."""
    if not isinstance(data, dict):
        raise ControllerError("GitHub branch protection response was not an object.")
    rsc = data.get("required_status_checks")
    if not isinstance(rsc, dict):
        raise ControllerError("Branch protection has no required status checks configured.")
    contexts: list[str] = []
    raw_contexts = rsc.get("contexts")
    if isinstance(raw_contexts, list):
        contexts.extend(str(item) for item in raw_contexts if isinstance(item, str) and item.strip())
    raw_checks = rsc.get("checks")
    if isinstance(raw_checks, list):
        for entry in raw_checks:
            if isinstance(entry, dict) and isinstance(entry.get("context"), str) and entry["context"].strip():
                contexts.append(entry["context"])
    required = sorted(set(contexts))
    enforce = bool((data.get("enforce_admins") or {}).get("enabled")) \
        if isinstance(data.get("enforce_admins"), dict) else False
    reviews = data.get("required_pull_request_reviews")
    approvals = 0
    if isinstance(reviews, dict):
        value = reviews.get("required_approving_review_count", 0)
        approvals = value if isinstance(value, int) and value > 0 else 0
    return {"required_checks": required, "enforce_admins": enforce, "required_approvals": approvals}


def parse_timezone(value: str | None) -> tzinfo:
    """Resolve local, fixed-offset (UTC+02:00) or IANA time zone names."""
    raw = (value or "local").strip()
    if raw.lower() == "local":
        return datetime.now().astimezone().tzinfo or timezone.utc
    match = re.fullmatch(r"(?:UTC)?\s*([+-])(\d{1,2})(?::?(\d{2}))?", raw, re.IGNORECASE)
    if match:
        sign = 1 if match.group(1) == "+" else -1
        hours = int(match.group(2))
        minutes = int(match.group(3) or 0)
        if hours > 23 or minutes > 59:
            raise ControllerError(f"Invalid fixed time zone offset: {raw!r}.")
        return timezone(sign * timedelta(hours=hours, minutes=minutes), name=raw)
    if raw.upper() in {"UTC", "GMT", "Z"}:
        return timezone.utc
    try:
        return ZoneInfo(raw)
    except Exception as error:
        raise ControllerError(
            f"Unknown time zone {raw!r}. Use 'local', 'UTC+HH:MM', or install the "
            "optional tzdata package for IANA zone names."
        ) from error


@dataclass
class Config:
    timezone: str = "local"
    window_start_hour: int = 9
    window_hours: int = 12
    min_interval_minutes: int = 20
    max_interval_minutes: int = 60
    max_updates: int = 100
    max_attempts_per_update: int = 3
    worker_command: list[str] | None = None
    worker_timeout_seconds: int = 7200
    worker_model: str = "opencode/deepseek-v4.1-flash-free"
    worker_cli: str | None = None
    publish: bool = False
    auto_merge: bool = False
    base_branch: str = "main"
    remote: str = "origin"
    github_cli: str = "gh"
    verification: list[dict[str, Any]] = field(default_factory=list)
    blocking_files: list[str] = field(default_factory=list)
    license_file: str = "LICENSE"
    ci_poll_seconds: int = 20
    ci_timeout_seconds: int = 1800
    lock_stale_seconds: int = 21600
    tz: tzinfo = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.tz = parse_timezone(self.timezone) if isinstance(self.timezone, str) else timezone.utc


def validate_config(config: Config, *, roadmap_size: int | None = None) -> None:
    for name in ("window_start_hour", "window_hours", "min_interval_minutes", "max_interval_minutes",
                 "max_updates", "max_attempts_per_update", "worker_timeout_seconds",
                 "ci_poll_seconds", "ci_timeout_seconds", "lock_stale_seconds"):
        value = getattr(config, name)
        if not isinstance(value, int) or isinstance(value, bool):
            raise ControllerError(f"{name} must be an integer.")
    if not isinstance(config.timezone, str) or not config.timezone.strip():
        raise ControllerError("timezone must be a non-empty string.")
    if not 0 <= config.window_start_hour <= 23:
        raise ControllerError("window_start_hour must be an integer from 0 through 23.")
    if not 1 <= config.window_hours <= 24:
        raise ControllerError("window_hours must be an integer from 1 through 24.")
    if config.min_interval_minutes < 1 or config.max_interval_minutes < config.min_interval_minutes:
        raise ControllerError("Interval bounds must satisfy 1 <= min_interval_minutes <= max_interval_minutes.")
    if config.max_updates < 1 or (roadmap_size is not None and config.max_updates > roadmap_size):
        raise ControllerError("max_updates must be between 1 and the number of roadmap updates.")
    if config.max_attempts_per_update < 1:
        raise ControllerError("max_attempts_per_update must be at least 1.")
    if config.worker_timeout_seconds <= 0 or config.ci_timeout_seconds <= 0:
        raise ControllerError("Worker and CI timeouts must be positive.")
    if not isinstance(config.worker_model, str) or not config.worker_model.strip():
        raise ControllerError("worker_model must be a non-empty provider/model identifier.")
    if config.worker_cli is not None and (not isinstance(config.worker_cli, str) or not config.worker_cli.strip()):
        raise ControllerError("worker_cli must be null or a non-empty command or path.")
    if config.worker_command is not None and (
            not isinstance(config.worker_command, list) or not config.worker_command
            or not all(isinstance(part, str) and part for part in config.worker_command)):
        raise ControllerError("worker_command must be null or a non-empty list of strings.")
    if not isinstance(config.publish, bool) or not isinstance(config.auto_merge, bool):
        raise ControllerError("publish and auto_merge must be booleans.")
    for name in ("base_branch", "remote", "github_cli", "license_file"):
        value = getattr(config, name)
        if not isinstance(value, str) or not value.strip():
            raise ControllerError(f"{name} must be a non-empty string.")
    if not isinstance(config.blocking_files, list) or not all(
            isinstance(item, str) and item.strip() for item in config.blocking_files):
        raise ControllerError("blocking_files must be a list of non-empty relative paths.")
    if config.ci_poll_seconds <= 0 or config.lock_stale_seconds <= 0:
        raise ControllerError("Poll and lock timeouts must be positive.")
    if not isinstance(config.verification, list) or not config.verification:
        raise ControllerError("verification must configure at least one local check.")
    for index, check in enumerate(config.verification):
        if not isinstance(check, dict) or not isinstance(check.get("name"), str) or not check["name"].strip():
            raise ControllerError(f"verification[{index}] needs a non-empty name.")
        command = check.get("command")
        if not isinstance(command, list) or not command or not all(isinstance(part, str) and part for part in command):
            raise ControllerError(f"verification[{index}].command must be a non-empty string list.")
        timeout = check.get("timeout_seconds", 900)
        if not isinstance(timeout, int) or timeout <= 0:
            raise ControllerError(f"verification[{index}].timeout_seconds must be positive.")
        env = check.get("env")
        if env is not None and (not isinstance(env, dict) or not all(
                isinstance(key, str) and key and isinstance(value, str)
                for key, value in env.items())):
            raise ControllerError(f"verification[{index}].env must be an object of string values.")


def load_config(path: Path) -> Config:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ControllerError(f"Configuration file not found: {path}") from error
    except (OSError, ValueError) as error:
        raise ControllerError(f"Could not read configuration {path}: {error}") from error
    if not isinstance(raw, dict):
        raise ControllerError("Configuration must be a JSON object.")
    ignored = {key for key in raw if key.startswith("_") or key == "schema_version"}
    known = set(Config.__dataclass_fields__) - {"tz"}
    unknown = set(raw) - known - ignored
    if unknown:
        raise ControllerError("Unknown configuration key(s): " + ", ".join(sorted(unknown)))
    data = {key: value for key, value in raw.items() if key in known}
    try:
        config = Config(**data)
    except TypeError as error:
        raise ControllerError(f"Invalid configuration: {error}") from error
    validate_config(config)
    return config


def porcelain_changed_files(text: str) -> list[str]:
    changed: list[str] = []
    for line in (text or "").splitlines():
        if len(line) > 3:
            entry = line[3:].strip().strip('"')
            if " -> " in entry:
                entry = entry.split(" -> ", 1)[1]
            changed.append(entry)
    return changed


def source_changed_files(text: str) -> list[str]:
    """Changed paths excluding controller-owned progress/history bookkeeping."""
    return [path for path in porcelain_changed_files(text) if path not in CONTROLLER_STATE_PATHS]


def load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ControllerError(f"Could not read JSON {path}: {error}") from error
    if not isinstance(data, dict):
        raise ControllerError(f"Expected a JSON object in {path}.")
    return data


def save_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(temporary, path)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(temporary)


def load_roadmap(path: Path) -> dict[str, Any]:
    roadmap = load_json(path)
    validate_roadmap(roadmap)
    return roadmap


def validate_roadmap(roadmap: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    updates = roadmap.get("updates")
    if not isinstance(updates, list) or not updates:
        return ["Roadmap has no updates list."]
    expected = roadmap.get("total_updates", len(updates))
    if expected != len(updates):
        issues.append(f"Roadmap total_updates={expected} does not match {len(updates)} entries.")
    if len(updates) > 100:
        issues.append("Roadmap exceeds the 100-update ceiling.")
    ids: list[int] = []
    versions: set[str] = set()
    categories = set(roadmap.get("categories", {}))
    for index, item in enumerate(updates, 1):
        if not isinstance(item, dict):
            issues.append(f"Roadmap update #{index} is not an object.")
            continue
        missing = [name for name in REQUIRED_UPDATE_FIELDS if not item.get(name)]
        if missing:
            issues.append(f"Roadmap update #{index} missing field(s): {', '.join(missing)}.")
        item_id = item.get("id")
        if item_id != index:
            issues.append(f"Roadmap update #{index} has id={item_id!r}; expected {index}.")
        if isinstance(item_id, int):
            ids.append(item_id)
        version = item.get("version")
        if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
            issues.append(f"Roadmap update {item_id} has invalid version {version!r}.")
        elif version in versions:
            issues.append(f"Duplicate roadmap version: {version}.")
        else:
            versions.add(version)
        if item.get("category") not in categories:
            issues.append(f"Roadmap update {item_id} has unknown category {item.get('category')!r}.")
        if item.get("priority") not in {"P0", "P1", "P2"}:
            issues.append(f"Roadmap update {item_id} has invalid priority {item.get('priority')!r}.")
    if len(set(ids)) != len(ids):
        issues.append("Roadmap update ids are not unique.")
    return issues


def new_state(roadmap: dict[str, Any]) -> dict[str, Any]:
    updates = []
    for item in roadmap["updates"]:
        updates.append({
            "id": item["id"],
            "version": item["version"],
            "category": item["category"],
            "priority": item["priority"],
            "title": item["title"],
            "status": "PLANNED",
            "attempts": 0,
            "provider_pauses": 0,
            "branch": None,
            "commit": None,
            "pr_url": None,
            "pr_number": None,
            "local_verification": None,
            "github_verification": None,
            "deployment_result": None,
            "error": None,
            "blocked_reason": None,
            "started_at": None,
            "implemented_at": None,
            "local_verified_at": None,
            "pushed_at": None,
            "ci_verified_at": None,
            "merged_at": None,
            "completed_at": None,
            "last_failure_at": None,
        })
    return {
        "schema_version": 1,
        "project": roadmap.get("project", "fixture-doctor"),
        "next_update_id": 1,
        "last_attempt_at": None,
        "next_attempt_at": None,
        "provider_paused": False,
        "provider_paused_at": None,
        "provider_pause_reason": None,
        "updates": updates,
    }


def compute_counts(state: dict[str, Any]) -> dict[str, Any]:
    by_status = {status: 0 for status in STATUSES}
    for item in state["updates"]:
        by_status[item["status"]] = by_status.get(item["status"], 0) + 1
    successful = [item for item in state["updates"] if item["status"] in SUCCESS_STATUSES]
    published = [
        {"id": item["id"], "version": item["version"], "commit": item["commit"], "pr_url": item["pr_url"]}
        for item in state["updates"] if item["status"] in {"MERGED", "POST_RELEASE_VERIFIED"}
    ]
    verified = [
        {"id": item["id"], "version": item["version"], "commit": item["commit"],
         "pr_url": item["pr_url"], "release_url": item.get("release_url"),
         "completed_at": item.get("completed_at")}
        for item in state["updates"] if item["status"] == "POST_RELEASE_VERIFIED"
    ]
    return {
        "planned_total": len(state["updates"]),
        "planned_remaining": by_status["PLANNED"],
        "attempted": sum(item["attempts"] > 0 for item in state["updates"]),
        "successful": len(successful),
        "failed": by_status["FAILED"],
        "awaiting_review": sum(item["status"] in REVIEW_STATUSES for item in state["updates"]),
        "published_releases": published,
        "verified_releases": verified,
        "by_status": by_status,
    }


def window_for(now: datetime, config: Config) -> dict[str, Any]:
    local = now.astimezone(config.tz) if now.tzinfo else now.replace(tzinfo=config.tz)
    start = local.replace(hour=config.window_start_hour, minute=0, second=0, microsecond=0)
    if local < start:
        start -= timedelta(days=1)
    end = start + timedelta(hours=config.window_hours)
    active = start <= local < end
    return {
        "active": active,
        "start": start,
        "end": end,
        "next_start": start + timedelta(days=1),
        "now": local,
    }


def random_interval_seconds(rng: random.Random, config: Config) -> int:
    return rng.randint(config.min_interval_minutes * 60, config.max_interval_minutes * 60)


def slugify(value: str, limit: int = 48) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:limit].rstrip("-") or "update"


def branch_name(item: dict[str, Any]) -> str:
    return f"update/{item['id']:03d}-{slugify(item['title'])}"


def cmd_tokens(root: Path, item: dict[str, Any]) -> dict[str, str]:
    return {
        "{root}": str(root),
        "{src}": str(root / "src"),
        "{python}": sys.executable,
        "{id}": f"{item['id']:03d}",
        "{version}": str(item["version"]),
        "{title}": str(item["title"]),
        "{branch}": str(item.get("branch") or branch_name(item)),
    }


def expand_value(value: str, tokens: dict[str, str]) -> str:
    text = str(value)
    for token, replacement in tokens.items():
        text = text.replace(token, replacement)
    return text


def expand_command(command: list[str], *, root: Path, item: dict[str, Any]) -> list[str]:
    tokens = cmd_tokens(root, item)
    return [expand_value(part, tokens) for part in command]


def expand_env(env: dict[str, str] | None, *, root: Path, item: dict[str, Any]) -> dict[str, str] | None:
    if not env:
        return None
    tokens = cmd_tokens(root, item)
    return {key: expand_value(value, tokens) for key, value in env.items()}


def resolve_gh(config: Config) -> str | None:
    configured = (config.github_cli or "gh").strip()
    if configured != "gh":
        return shutil.which(configured) or (configured if Path(configured).is_file() else None)
    found = shutil.which("gh")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    if local:
        pointer = Path(local) / "CodexTools" / "GitHubCLI" / "cli-path.txt"
        if pointer.is_file():
            with contextlib.suppress(OSError):
                first = pointer.read_text(encoding="utf-8").splitlines()[0].strip()
                if Path(first).is_file():
                    return first
    return None


def provider_unavailable_message(result: CommandResult) -> str:
    """Summarize a worker provider-unavailable result, including JSON details."""
    detail = ""
    candidate = (result.stdout or "").strip()
    if candidate.startswith("{"):
        with contextlib.suppress(ValueError):
            payload = json.loads(candidate)
            if isinstance(payload, dict):
                for value in (payload.get("error"), payload.get("detail")):
                    if isinstance(value, str) and value.strip():
                        detail = value.strip()
                        break
                provider = payload.get("provider")
                if not detail and isinstance(provider, dict):
                    value = provider.get("detail")
                    if isinstance(value, str) and value.strip():
                        detail = value.strip()
    if not detail:
        lines = [
            line.strip()
            for line in (result.stderr or result.stdout or "").splitlines()
            if line.strip() and line.strip() not in {"{", "}"}
        ]
        if lines:
            detail = lines[-1]
    detail = " ".join(detail.split())[:300]
    return "AI provider unavailable" + (": " + detail if detail else ".")


def parse_worker(value: str | None) -> list[str] | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        raise ControllerError("--worker cannot be empty.")
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except ValueError as error:
            raise ControllerError(f"--worker JSON is invalid: {error}") from error
        if not isinstance(parsed, list) or not parsed or not all(isinstance(part, str) for part in parsed):
            raise ControllerError("--worker JSON must be a non-empty list of strings.")
        return parsed
    if os.name == "nt":
        # Windows paths keep backslashes; strip the outer quotes shlex leaves in non-POSIX mode.
        parts = []
        for part in shlex.split(text, posix=False):
            if len(part) >= 2 and part[0] == part[-1] and part[0] in "\"'":
                part = part[1:-1]
            parts.append(part)
        return parts
    return shlex.split(text, posix=True)


class Controller:
    def __init__(
        self,
        root: Path,
        config: Config,
        roadmap: dict[str, Any],
        state: dict[str, Any] | None = None,
        *,
        runner: Callable[..., CommandResult] = run_command,
        now_fn: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        monotonic_fn: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        json_output: bool = False,
    ) -> None:
        self.root = Path(root).resolve()
        self.config = config
        self.roadmap = roadmap
        self.runner = runner
        self.now = now_fn
        self.monotonic = monotonic_fn
        self.sleep = sleeper
        self.rng: random.Random = rng or random.SystemRandom()
        self.json_output = json_output
        self.automation = self.root / "automation"
        self.state_path = self.automation / STATE_FILENAME
        self.history_path = self.automation / HISTORY_FILENAME
        self.audit_path = self.automation / "audit.log"
        self.run_dir = self.automation / "runs"
        self.lock_path = self.automation / ".controller.lock"
        self.runner_lock_path = self.automation / ".runner.lock"
        self.stop_path = self.automation / "STOP"
        self.required_checks_cache: list[str] | None = None
        if state is None:
            if self.state_path.is_file():
                state = load_json(self.state_path)
            else:
                state = new_state(roadmap)
        self.state = state
        validate_config(config, roadmap_size=len(roadmap["updates"]))

    # ----- persistence and reporting -------------------------------------------------
    def emit(self, payload: dict[str, Any], text: str) -> None:
        if self.json_output:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(text)

    def now_iso(self) -> str:
        return iso_utc(self.now())

    def save(self) -> None:
        save_json_atomic(self.state_path, self.state)
        self.write_history()

    def write_history(self) -> None:
        counts = compute_counts(self.state)
        lines = [
            "# Fixture Doctor update history",
            "",
            "This file is maintained by `automation/controller.py` from `automation/update-progress.json`.",
            "It records only real attempts; planned updates remain in `automation/ROADMAP.md`.",
            "",
            f"- Updates tracked: {counts['planned_total']}",
            f"- Attempted: {counts['attempted']}",
            f"- Successful candidates: {counts['successful']}",
            f"- Failed: {counts['failed']}",
            f"- Awaiting review: {counts['awaiting_review']}",
            f"- Published releases: {len(counts['published_releases'])}",
            "",
        ]
        rows = [item for item in self.state["updates"] if item["attempts"] > 0 or item["status"] != "PLANNED"]
        if rows:
            lines += [
                "| ID | Version | Title | Status | Attempts | Branch | Commit | PR | Last updated |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
            for item in rows:
                updated = item.get("completed_at") or item.get("last_failure_at") or item.get("ci_verified_at") \
                    or item.get("local_verified_at") or item.get("started_at") or "-"
                lines.append(
                    f"| {item['id']:03d} | {item['version']} | {self._escape_cell(item['title'])} | "
                    f"{item['status']} | {item['attempts']} | {item.get('branch') or '-'} | "
                    f"{item.get('commit') or '-'} | {item.get('pr_url') or '-'} | {updated} |"
                )
            lines.append("")
        else:
            lines += ["No update attempts have been recorded yet.", ""]
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        self.history_path.write_text("\n".join(lines), encoding="utf-8", newline="\n")

    @staticmethod
    def _escape_cell(value: str) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    def audit(self, event: str, **fields: Any) -> None:
        record = {"timestamp": self.now_iso(), "event": event, **fields}
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(record, ensure_ascii=True, sort_keys=True) + "\n")

    @contextlib.contextmanager
    def _owned_lock(self, path: Path, label: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        token = secrets.token_hex(16)
        if path.exists():
            record: dict[str, Any] = {}
            with contextlib.suppress(OSError, ValueError):
                parsed = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    record = parsed
            age = time.time() - path.stat().st_mtime
            owner = record.get("pid")
            alive = isinstance(owner, int) and pid_alive(owner)
            if age > self.config.lock_stale_seconds or (isinstance(owner, int) and not alive):
                with contextlib.suppress(OSError):
                    path.unlink()
            else:
                raise ControllerError(f"{label} is already held: {path} (pid {owner})")
        try:
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps({"pid": os.getpid(), "token": token, "started": self.now_iso()}) + "\n")
        except FileExistsError as error:
            raise ControllerError(f"{label} is already held: {path}") from error
        try:
            yield
        finally:
            with contextlib.suppress(OSError, ValueError):
                if path.exists():
                    current = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(current, dict) and current.get("token") == token:
                        path.unlink()

    @contextlib.contextmanager
    def lock(self):
        with self._owned_lock(self.lock_path, "Controller lock"):
            yield

    @contextlib.contextmanager
    def run_lock(self):
        with self._owned_lock(self.runner_lock_path, "Scheduler lock"):
            yield

    def select_update(self, update_id: int | None) -> dict[str, Any] | None:
        if update_id is not None:
            for item in self.state["updates"]:
                if item["id"] == update_id:
                    return item
            raise ControllerError(f"Unknown update id: {update_id}")
        return None

    def next_planned(self) -> dict[str, Any] | None:
        candidates = [
            item for item in self.state["updates"]
            if item["status"] == "PLANNED" and item["id"] <= self.config.max_updates
        ]
        return min(candidates, key=lambda item: item["id"]) if candidates else None

    def next_work_item(self) -> dict[str, Any] | None:
        """Return the earliest PLANNED or FAILED update inside the campaign."""
        candidates = [
            item for item in self.state["updates"]
            if item["status"] in {"PLANNED", "FAILED"} and item["id"] <= self.config.max_updates
        ]
        return min(candidates, key=lambda item: item["id"]) if candidates else None

    def pending_publication(self) -> dict[str, Any] | None:
        """Return an earlier update whose publication pipeline still needs completion."""
        statuses = {"LOCAL_TESTS_PASSED", "PUSHED", "AWAITING_REVIEW", "CI_PASSED", "MERGED"}
        candidates = [
            item for item in self.state["updates"]
            if item["status"] in statuses and item["id"] <= self.config.max_updates
        ]
        return min(candidates, key=lambda item: item["id"]) if candidates else None

    def verified_release_count(self) -> int:
        return sum(item["status"] == "POST_RELEASE_VERIFIED" for item in self.state["updates"])

    def transition(self, item: dict[str, Any], new_status: str, **fields: Any) -> None:
        if new_status not in STATUSES:
            raise ControllerError(f"Unknown status: {new_status}")
        current = item["status"]
        if new_status != current and new_status not in TRANSITIONS.get(current, set()):
            raise ControllerError(f"Invalid state transition for update {item['id']:03d}: {current} -> {new_status}")
        item["status"] = new_status
        item.update(fields)

    def clear_provider_pause(self) -> bool:
        was_paused = bool(self.state.get("provider_paused"))
        self.state["provider_paused"] = False
        self.state["provider_paused_at"] = None
        self.state["provider_pause_reason"] = None
        return was_paused

    def pause_for_provider(self, item: dict[str, Any], message: str, run_id: str, *,
                           previous_status: str, previous_error: str | None,
                           previous_last_failure_at: str | None) -> int:
        """Pause development when the worker reports provider unavailability.

        A clean worktree is restored to its pre-attempt scheduling state so an
        unavailable model never consumes an attempt or looks completed. If the
        worker left changes behind, they are preserved and flagged instead of
        being discarded.
        """
        timestamp = self.now_iso()
        status = self.git("status", "--porcelain")
        dirty = status.returncode != 0 or bool(source_changed_files(status.stdout))
        item["provider_pauses"] = int(item.get("provider_pauses") or 0) + 1
        if item.get("attempts", 0) > 0:
            item["attempts"] -= 1
        self.state["provider_paused"] = True
        self.state["provider_paused_at"] = timestamp
        self.state["provider_pause_reason"] = message
        self.state["next_attempt_at"] = iso_utc(
            self.now() + timedelta(seconds=random_interval_seconds(self.rng, self.config))
        )
        if dirty:
            self.fail_update(
                item,
                message + " The worker left uncommitted changes; they were preserved for inspection. "
                          "Clean the worktree before resuming.",
                run_id=run_id,
            )
            self.audit("provider_unavailable_dirty", update=item["id"], version=item["version"],
                       reason=message, run_id=run_id, next_attempt_at=self.state["next_attempt_at"])
            self.emit(
                {"update": item["id"], "status": "FAILED", "provider_paused": True,
                 "dirty_worktree": True, "run_id": run_id, "next_attempt_at": self.state["next_attempt_at"]},
                f"Update {item['id']:03d} paused because the AI provider is unavailable; uncommitted changes "
                "were preserved for inspection. Scheduler paused.",
            )
            return PROVIDER_PAUSED_EXIT
        if previous_status == "FAILED":
            self.transition(
                item,
                "FAILED",
                error=previous_error,
                blocked_reason=message,
                last_failure_at=previous_last_failure_at,
                started_at=None,
                implemented_at=None,
            )
        else:
            self.transition(
                item,
                "PLANNED",
                error=None,
                blocked_reason=message,
                started_at=None,
                implemented_at=None,
            )
        self.save()
        self.audit("provider_unavailable", update=item["id"], version=item["version"], reason=message,
                   run_id=run_id, attempts=item["attempts"], next_attempt_at=self.state["next_attempt_at"])
        self.emit(
            {"update": item["id"], "version": item["version"], "provider_paused": True,
             "dirty_worktree": False, "attempts": item["attempts"], "run_id": run_id,
             "next_attempt_at": self.state["next_attempt_at"], "reason": message},
            f"Update {item['id']:03d} paused because the AI provider is unavailable. "
            "The update was not counted as an attempt or completed; retry is scheduled after the repository is clean.",
        )
        return PROVIDER_PAUSED_EXIT

    def begin_run_dir(self) -> str:
        run_id = self.now().astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + f"-{os.getpid()}"
        (self.run_dir / run_id).mkdir(parents=True, exist_ok=True)
        return run_id

    def write_output(self, run_id: str, name: str, text: str) -> str:
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-") or "output"
        path = self.run_dir / run_id / f"{safe}.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text or "", encoding="utf-8", newline="\n")
        return path.relative_to(self.root).as_posix()

    # ----- git and command helpers ---------------------------------------------------
    def git(self, *args: str, timeout: int = 120) -> CommandResult:
        return self.runner(["git", "-C", str(self.root), *args], self.root, timeout, None)

    def git_required(self, *args: str, timeout: int = 120) -> str:
        result = self.git(*args, timeout=timeout)
        if result.returncode:
            detail = (result.stderr or result.stdout).strip()
            raise ControllerError(f"Git {' '.join(args[:2])} failed: {detail or 'unknown error'}")
        return result.stdout.strip()

    def resolve_gh_required(self) -> str:
        gh = resolve_gh(self.config)
        if not gh:
            raise ControllerError("GitHub CLI not found. Install gh or configure github_cli.")
        return gh

    def github_slug(self) -> str:
        remote = self.git_required("remote", "get-url", self.config.remote)
        return parse_github_slug(remote)

    def fetch_required_checks(self, gh: str, *, refresh: bool = False) -> list[str]:
        if self.required_checks_cache is not None and not refresh:
            return self.required_checks_cache
        slug = self.github_slug()
        result = self.runner(
            [gh, "api", f"repos/{slug}/branches/{self.config.base_branch}/protection"],
            self.root, 120, None,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()[:300]
            raise ControllerError(
                f"Required GitHub CI gates are not available: branch protection on "
                f"{self.config.base_branch} could not be read ({detail or 'unknown error'})."
            )
        try:
            data = json.loads(result.stdout)
        except ValueError as error:
            raise ControllerError("Could not parse GitHub branch protection response.") from error
        gates = parse_required_checks(data)
        if not gates["required_checks"]:
            raise ControllerError("Branch protection has no required status checks configured; refusing automatic publication.")
        if not gates["enforce_admins"]:
            raise ControllerError("Branch protection does not enforce rules for administrators; refusing automatic publication.")
        if gates["required_approvals"] > 0 and self.config.auto_merge:
            raise ControllerError(
                "Branch protection requires pull request approvals; automatic merging will not bypass human review."
            )
        self.required_checks_cache = gates["required_checks"]
        return self.required_checks_cache

    # ----- verification --------------------------------------------------------------
    def run_verification(self, item: dict[str, Any], run_id: str) -> dict[str, Any]:
        checks = []
        passed = True
        for index, check in enumerate(self.config.verification):
            command = expand_command(check["command"], root=self.root, item=item)
            check_env = expand_env(check.get("env"), root=self.root, item=item)
            started = self.monotonic()
            result = self.runner(command, self.root, int(check.get("timeout_seconds", 900)), check_env)
            duration = round(self.monotonic() - started, 3)
            log = self.write_output(
                run_id,
                f"{index + 1:02d}-{check['name']}",
                f"$ {' '.join(command)}\n\n[exit {result.returncode}]\n\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}\n",
            )
            ok = result.returncode == 0
            passed = passed and ok
            checks.append({
                "name": check["name"],
                "command": command,
                "exit_code": result.returncode,
                "status": "PASS" if ok else "FAIL",
                "duration_seconds": duration,
                "log": log,
            })
        return {
            "passed": passed,
            "checks": checks,
            "verified_at": self.now_iso(),
        }

    def verify_update(self, item: dict[str, Any], run_id: str, dry_run: bool = False) -> tuple[bool, dict[str, Any]]:
        result = self.run_verification(item, run_id)
        if dry_run:
            self.audit("verification_dry_run", update=item["id"], passed=result["passed"])
            return result["passed"], result
        item["local_verification"] = result
        if result["passed"]:
            self.transition(item, "LOCAL_TESTS_PASSED", local_verified_at=self.now_iso(), error=None)
            self.save()
            self.audit("local_tests_passed", update=item["id"], version=item["version"])
            return True, result
        failed = [check["name"] for check in result["checks"] if check["status"] != "PASS"]
        self.fail_update(item, "Local verification failed: " + ", ".join(failed), run_id=run_id)
        return False, result

    def fail_update(self, item: dict[str, Any], message: str, **fields: Any) -> None:
        timestamp = self.now_iso()
        if item["status"] != "FAILED":
            self.transition(item, "FAILED", error=message, last_failure_at=timestamp, **fields)
        else:
            item.update(error=message, last_failure_at=timestamp, **fields)
        self.save()
        self.audit("update_failed", update=item["id"], version=item["version"], error=message)

    # ----- command: status/init/audit ------------------------------------------------
    def cmd_status(self) -> int:
        counts = compute_counts(self.state)
        window = window_for(self.now(), self.config)
        next_item = self.next_planned()
        payload = {
            "project": self.state.get("project"),
            "counts": counts,
            "verified_releases": len(counts["verified_releases"]),
            "max_updates": self.config.max_updates,
            "window": {
                "active": window["active"],
                "start": iso_utc(window["start"]),
                "end": iso_utc(window["end"]),
                "next_start": iso_utc(window["next_start"]),
                "timezone": self.config.timezone,
                "start_hour": self.config.window_start_hour,
                "hours": self.config.window_hours,
            },
            "next_planned": None if next_item is None else {
                "id": next_item["id"], "version": next_item["version"], "title": next_item["title"],
            },
            "last_attempt_at": self.state.get("last_attempt_at"),
            "next_attempt_at": self.state.get("next_attempt_at"),
            "provider_paused": bool(self.state.get("provider_paused")),
            "provider_paused_at": self.state.get("provider_paused_at"),
            "provider_pause_reason": self.state.get("provider_pause_reason"),
            "publish_enabled": self.config.publish,
            "stop_requested": self.stop_path.exists(),
        }
        published_count = len(counts["published_releases"])
        verified_count = len(counts["verified_releases"])
        lines = [
            f"Fixture Doctor controller - {counts['planned_total']} planned updates",
            f"Window: {'ACTIVE' if window['active'] else 'inactive'} "
            f"{iso_utc(window['start'])} .. {iso_utc(window['end'])} (next {iso_utc(window['next_start'])})",
            f"Planned remaining: {counts['planned_remaining']} | attempted: {counts['attempted']} | "
            f"successful: {counts['successful']} | failed: {counts['failed']} | awaiting review: {counts['awaiting_review']}",
            f"Published releases: {published_count} | verified releases: {verified_count}/{self.config.max_updates} | "
            f"publication enabled: {self.config.publish}",
        ]
        if next_item:
            lines.append(f"Next: {next_item['id']:03d} v{next_item['version']} - {next_item['title']}")
        else:
            lines.append("Next: none")
        lines.append(f"Last attempt: {self.state.get('last_attempt_at') or 'never'}")
        lines.append(f"Next attempt: {self.state.get('next_attempt_at') or 'not scheduled'}")
        if self.state.get("provider_paused"):
            lines.append(
                f"Provider paused: {self.state.get('provider_pause_reason') or 'unknown reason'} "
                f"(since {self.state.get('provider_paused_at') or 'unknown'})"
            )
        if self.stop_path.exists():
            lines.append("STOP file exists; the running loop will exit before the next attempt.")
        self.emit(payload, "\n".join(lines))
        return 0

    def cmd_init(self) -> int:
        if self.state_path.exists():
            raise ControllerError(f"State already exists: {self.state_path}. Refusing to overwrite history.")
        self.state = new_state(self.roadmap)
        self.save()
        self.audit("state_initialized", updates=len(self.state["updates"]))
        self.emit({"created": str(self.state_path), "updates": len(self.state["updates"])},
                  f"Created {self.state_path} with {len(self.state['updates'])} planned updates.")
        return 0

    def audit_state(self) -> list[str]:
        issues = validate_roadmap(self.roadmap)
        if self.state.get("schema_version") != 1:
            issues.append("State schema_version must be 1.")
        updates = self.state.get("updates")
        if not isinstance(updates, list):
            return issues + ["State has no updates list."]
        roadmap_by_id = {item["id"]: item for item in self.roadmap["updates"]}
        if len(updates) != len(roadmap_by_id):
            issues.append(f"State tracks {len(updates)} updates; roadmap has {len(roadmap_by_id)}.")
        seen_ids: set[int] = set()
        for item in updates:
            if not isinstance(item, dict):
                issues.append("State update entry is not an object.")
                continue
            item_id = item.get("id")
            if item_id in seen_ids:
                issues.append(f"Duplicate state update id: {item_id}.")
            seen_ids.add(item_id)
            roadmap_item = roadmap_by_id.get(item_id)
            if roadmap_item is None:
                issues.append(f"State update {item_id} is absent from the roadmap.")
                continue
            if item.get("title") != roadmap_item.get("title") or item.get("version") != roadmap_item.get("version"):
                issues.append(f"State update {item_id} title/version differs from the roadmap.")
            status = item.get("status")
            if status not in STATUSES:
                issues.append(f"State update {item_id} has invalid status {status!r}.")
                continue
            if not isinstance(item.get("attempts"), int) or item["attempts"] < 0:
                issues.append(f"State update {item_id} has invalid attempts.")
            if status in SUCCESS_STATUSES - {"LOCAL_TESTS_PASSED"} and not item.get("local_verified_at"):
                issues.append(f"State update {item_id} reached {status} without local verification.")
            if status in {"PUSHED", "CI_PASSED", "AWAITING_REVIEW", "MERGED", "POST_RELEASE_VERIFIED"} and not item.get("pr_url"):
                issues.append(f"State update {item_id} reached {status} without a PR URL.")
            if status in {"MERGED", "POST_RELEASE_VERIFIED"} and not (item.get("commit") and item.get("merged_at")):
                issues.append(f"State update {item_id} is {status} without merge metadata.")
            if status == "POST_RELEASE_VERIFIED" and not item.get("completed_at"):
                issues.append(f"State update {item_id} is verified post-release without completed_at.")
            if status == "FAILED" and not item.get("error"):
                issues.append(f"State update {item_id} is FAILED without an error.")
        versions = [item.get("version") for item in updates if isinstance(item, dict)]
        if len(versions) != len(set(versions)):
            issues.append("Duplicate versions detected in state.")
        if self.state.get("provider_paused") and not (
            self.state.get("provider_paused_at") and self.state.get("provider_pause_reason")
        ):
            issues.append("State is provider-paused without provider_paused_at and provider_pause_reason.")
        return issues

    def cmd_audit(self) -> int:
        issues = self.audit_state()
        payload = {"ok": not issues, "issues": issues, "counts": compute_counts(self.state)}
        text = "Automation state OK." if not issues else "Audit found issues:\n" + "\n".join(f"- {issue}" for issue in issues)
        self.emit(payload, text)
        return 0 if not issues else 1

    # ----- command: stop/resume/retry/recover ---------------------------------------
    def cmd_stop(self) -> int:
        self.stop_path.parent.mkdir(parents=True, exist_ok=True)
        self.stop_path.write_text(self.now_iso() + "\n", encoding="utf-8", newline="\n")
        self.audit("stop_requested")
        self.emit({"stop_file": str(self.stop_path)}, "Stop request recorded. The scheduler will exit before its next attempt.")
        return 0

    def cmd_resume(self) -> int:
        existed = self.stop_path.exists()
        with contextlib.suppress(FileNotFoundError):
            self.stop_path.unlink()
        self.audit("stop_cleared")
        self.emit({"cleared": existed}, "Stop request cleared." if existed else "No STOP file was present.")
        return 0

    def cmd_retry(self, update_id: int) -> int:
        with self.lock():
            item = self.select_update(update_id)
            assert item is not None
            if item["status"] != "FAILED":
                raise ControllerError(f"Update {update_id:03d} is {item['status']}; only FAILED updates can be retried.")
            if item.get("merged_at"):
                raise ControllerError(
                    f"Update {update_id:03d} was already merged; use 'post-verify {update_id}' instead of retry."
                )
            if item["attempts"] >= self.config.max_attempts_per_update:
                raise ControllerError(
                    f"Update {update_id:03d} already used {item['attempts']} attempt(s); "
                    f"the limit is {self.config.max_attempts_per_update}."
                )
            verification = item.get("local_verification") or {}
            if verification.get("passed") and item.get("pr_url") is None and item.get("local_verified_at"):
                self.transition(item, "LOCAL_TESTS_PASSED")
            else:
                self.transition(item, "PLANNED")
            item["error"] = None
            item["blocked_reason"] = None
            item["publication_failed_at"] = None
            self.save()
            self.audit("update_retry_queued", update=update_id, status=item["status"], attempts=item["attempts"])
            self.emit({"update": update_id, "status": item["status"], "attempts": item["attempts"]},
                      f"Update {update_id:03d} queued again as {item['status']} (attempts {item['attempts']}/{self.config.max_attempts_per_update}).")
            return 0

    def cmd_recover(self) -> int:
        with self.lock():
            recovered = []
            for item in self.state["updates"]:
                if item["status"] == "IN_PROGRESS":
                    self.transition(item, "FAILED", error="Recovered after an interrupted attempt.",
                                    last_failure_at=self.now_iso())
                    recovered.append(item["id"])
            if recovered:
                self.save()
                self.audit("recovered_in_progress", updates=recovered)
            self.emit({"recovered": recovered},
                      f"Recovered {len(recovered)} interrupted update(s)." if recovered else "No interrupted updates found.")
        return 0

    # ----- branch/worker/attempt -----------------------------------------------------
    def ensure_clean(self) -> None:
        status = self.git("status", "--porcelain")
        if status.returncode:
            detail = (status.stderr or status.stdout).strip()
            raise ControllerError(f"Git status --porcelain failed: {detail or 'unknown error'}")
        if source_changed_files(status.stdout):
            raise ControllerError("Working tree is not clean. Commit, stash, or discard changes before starting an attempt.")

    def ensure_branch(self, item: dict[str, Any]) -> str:
        self.ensure_clean()
        branch = item.get("branch") or branch_name(item)
        if not re.fullmatch(r"[A-Za-z0-9._/-]+", branch) or ".." in branch:
            raise ControllerError(f"Unsafe branch name in state: {branch!r}")
        current = self.git_required("rev-parse", "--abbrev-ref", "HEAD")
        if current != branch:
            exists = self.git("show-ref", "--verify", "--quiet", f"refs/heads/{branch}")
            if exists.returncode == 0:
                self.git_required("switch", branch)
            else:
                fetched = self.git("fetch", self.config.remote, self.config.base_branch, timeout=600)
                if fetched.returncode:
                    detail = (fetched.stderr or fetched.stdout).strip()
                    raise ControllerError(f"Could not fetch {self.config.remote}/{self.config.base_branch}: {detail}")
                self.git_required("switch", "-c", branch, f"{self.config.remote}/{self.config.base_branch}")
        return branch

    def fail_precondition(self, item: dict[str, Any], message: str) -> None:
        item["blocked_reason"] = message
        self.save()
        self.audit("attempt_blocked", update=item["id"], reason=message)

    def attempt(self, update_id: int | None = None, *, dry_run: bool = False,
                worker: list[str] | None = None, force: bool = False,
                no_publish: bool = False) -> int:
        with self.lock():
            if self.stop_path.exists():
                self.emit({"blocked": "STOP file exists"}, "STOP file exists; refusing to start a new attempt.")
                return 4
            window = window_for(self.now(), self.config)
            if not window["active"] and not force:
                self.emit(
                    {"blocked": "outside_window", "next_start": iso_utc(window["next_start"])},
                    f"Outside the active window. Next window starts {iso_utc(window['next_start'])}.",
                )
                return 4
            if update_id is not None:
                item = self.select_update(update_id)
            else:
                unfinished = next((candidate for candidate in self.state["updates"]
                                   if candidate["status"] in {"IN_PROGRESS", "IMPLEMENTED"}), None)
                if unfinished is not None:
                    message = (f"Update {unfinished['id']:03d} is {unfinished['status']}; "
                               "run 'verify' or 'recover' before starting another update.")
                    self.audit("attempt_blocked", update=unfinished["id"], reason=message)
                    self.emit({"blocked": "unfinished_update", "update": unfinished["id"],
                               "status": unfinished["status"]}, message)
                    return 4
                if self.config.publish:
                    pending = self.pending_publication()
                    if pending is not None:
                        message = (f"Update {pending['id']:03d} is {pending['status']}; finish publication "
                                   "with 'publish' or 'post-verify' before starting another update.")
                        self.audit("attempt_blocked", update=pending["id"], reason=message)
                        self.emit({"blocked": "pending_publication", "update": pending["id"],
                                   "status": pending["status"]}, message)
                        return 4
                item = self.next_work_item()
            if item is None:
                if self._campaign_complete(0):
                    return 0
                self.emit({"planned_remaining": 0}, "No planned updates remain.")
                return 0
            if item["status"] == "FAILED" and item.get("merged_at"):
                raise ControllerError(
                    f"Update {item['id']:03d} merged but post-release verification failed; run 'post-verify' instead."
                )
            if item["status"] == "FAILED" and item.get("publication_failed_at"):
                raise ControllerError(
                    f"Update {item['id']:03d} failed publication; inspect the error and run 'retry {item['id']}' "
                    "explicitly before another automated attempt."
                )
            if update_id is not None:
                if item["status"] not in {"PLANNED", "FAILED"}:
                    raise ControllerError(f"Update {update_id:03d} is {item['status']}; start only PLANNED or FAILED updates.")
                if item["status"] == "FAILED" and item["attempts"] >= self.config.max_attempts_per_update:
                    raise ControllerError(f"Update {update_id:03d} exhausted its retry budget.")
                if item["id"] > self.config.max_updates:
                    raise ControllerError(f"Update {update_id:03d} is beyond max_updates={self.config.max_updates}.")
            worker_command = worker or self.config.worker_command
            if dry_run:
                payload = {
                    "dry_run": True,
                    "update": {"id": item["id"], "version": item["version"], "title": item["title"], "status": item["status"]},
                    "branch": item.get("branch") or branch_name(item),
                    "worker_configured": bool(worker_command),
                    "worker_model": self.config.worker_model,
                    "worker_cli": self.config.worker_cli,
                    "provider_paused": bool(self.state.get("provider_paused")),
                    "publish_enabled": self.config.publish,
                    "window": {"active": window["active"], "start": iso_utc(window["start"]), "end": iso_utc(window["end"])},
                    "random_interval_minutes": [self.config.min_interval_minutes, self.config.max_interval_minutes],
                }
                self.emit(payload, f"DRY RUN: would start update {item['id']:03d} v{item['version']} on {payload['branch']} "
                                   f"(worker {'configured' if worker_command else 'not configured'}, publish={self.config.publish}).")
                return 0
            if not worker_command:
                self.audit("worker_missing", update=item["id"])
                self.emit({"blocked": "no_worker", "update": item["id"]},
                          "No worker command is configured. Set worker_command in automation/config.json or pass --worker. "
                          "The update remains PLANNED.")
                return 3
            if self.state.get("provider_paused"):
                status = self.git("status", "--porcelain")
                if status.returncode != 0 or source_changed_files(status.stdout):
                    reason = "Provider paused with uncommitted changes; clean the worktree before resuming."
                    self.audit("attempt_blocked_provider_pause", update=item["id"], reason=reason)
                    self.emit({"blocked": "provider_pause_dirty_worktree", "update": item["id"]}, reason)
                    return PROVIDER_PAUSED_EXIT
            if item["attempts"] >= self.config.max_attempts_per_update:
                raise ControllerError(f"Update {item['id']:03d} exhausted its retry budget.")
            previous_status = item["status"]
            previous_error = item.get("error")
            previous_last_failure_at = item.get("last_failure_at")
            branch = self.ensure_branch(item)
            run_id = self.begin_run_dir()
            self.transition(item, "IN_PROGRESS")
            item.update(
                attempts=item["attempts"] + 1,
                branch=branch,
                error=None,
                blocked_reason=None,
                started_at=self.now_iso(),
            )
            self.save()
            self.audit("attempt_started", update=item["id"], version=item["version"], attempt=item["attempts"], branch=branch)
            command = expand_command(worker_command, root=self.root, item=item)
            environment = {
                "FIXTURE_DOCTOR_UPDATE_ID": f"{item['id']:03d}",
                "FIXTURE_DOCTOR_VERSION": str(item["version"]),
                "FIXTURE_DOCTOR_TITLE": str(item["title"]),
                "FIXTURE_DOCTOR_BRANCH": branch,
                "FIXTURE_DOCTOR_RUN_ID": run_id,
            }
            result = self.runner(command, self.root, self.config.worker_timeout_seconds, environment)
            self.write_output(run_id, "worker", f"$ {' '.join(command)}\n\n[exit {result.returncode}]\n\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}\n")
            if result.returncode == PROVIDER_UNAVAILABLE_EXIT:
                message = provider_unavailable_message(result)
                return self.pause_for_provider(
                    item,
                    message,
                    run_id,
                    previous_status=previous_status,
                    previous_error=previous_error,
                    previous_last_failure_at=previous_last_failure_at,
                )
            if result.returncode != 0:
                self.clear_provider_pause()
                self.fail_update(item, f"Worker exited with code {result.returncode}. See {self.run_dir.relative_to(self.root).as_posix()}/{run_id}/worker.log")
                self.emit({"update": item["id"], "status": "FAILED", "worker_exit": result.returncode},
                          f"Update {item['id']:03d} FAILED in worker (exit {result.returncode}). Logs preserved.")
                return 1
            self.clear_provider_pause()
            self.transition(item, "IMPLEMENTED", implemented_at=self.now_iso())
            self.save()
            self.audit("worker_finished", update=item["id"], run_id=run_id)
            passed, verification = self.verify_update(item, run_id)
            if not passed:
                self.emit({"update": item["id"], "status": "FAILED", "verification": verification},
                          f"Update {item['id']:03d} FAILED local verification. Publication is blocked.")
                return 1
            if not self.config.publish or no_publish:
                self.emit({"update": item["id"], "status": item["status"], "verification": verification},
                          f"Update {item['id']:03d} passed local verification ({item['status']}). Publication is disabled or skipped.")
                return 0
            return self._publish(item, dry_run=False)

    # ----- publication gates ----------------------------------------------------------
    def publication_blockers(self, item: dict[str, Any]) -> list[str]:
        blockers: list[str] = []
        if not self.config.publish:
            blockers.append("Publication is disabled in automation/config.json (publish=false).")
            return blockers
        for relative in self.config.blocking_files:
            path = self.root / relative
            if path.is_file() and path.read_text(encoding="utf-8", errors="replace").strip():
                blockers.append(f"Publication blocker file exists and is not empty: {relative}")
        license_path = self.root / self.config.license_file
        if not license_path.is_file():
            blockers.append(f"License file is missing: {self.config.license_file}")
        else:
            text = license_path.read_text(encoding="utf-8", errors="replace")
            if re.search(r"\[(?:year|copyright holder)\]", text, re.IGNORECASE):
                blockers.append(f"License file still contains placeholders: {self.config.license_file}")
        remote = self.git("remote", "get-url", self.config.remote)
        if remote.returncode:
            blockers.append(f"Git remote {self.config.remote!r} is not configured.")
        gh = resolve_gh(self.config)
        if not gh:
            blockers.append("GitHub CLI (gh) was not found.")
        else:
            auth = self.runner([gh, "auth", "status"], self.root, 60, None)
            if auth.returncode:
                blockers.append("GitHub CLI is not authenticated. Run gh auth login as the repository owner.")
            else:
                try:
                    self.fetch_required_checks(gh, refresh=True)
                except ControllerError as error:
                    blockers.append(str(error))
        if item.get("branch") and item["branch"] == self.config.base_branch:
            blockers.append("Refusing to publish directly from the base branch.")
        if item.get("status") in {"LOCAL_TESTS_PASSED", "PUSHED", "AWAITING_REVIEW", "CI_PASSED"}:
            current = self.git("rev-parse", "--abbrev-ref", "HEAD")
            if current.returncode == 0 and item.get("branch") and current.stdout.strip() != item["branch"]:
                blockers.append(f"Checked-out branch {current.stdout.strip()!r} does not match update branch {item['branch']!r}.")
        return blockers

    def staged_secret_scan(self) -> list[str]:
        diff = self.runner(["git", "-C", str(self.root), "diff", "--cached", "--no-ext-diff", "--unified=0"],
                           self.root, 120, None)
        if diff.returncode:
            raise ControllerError("Could not inspect the staged diff for secrets.")
        hits = []
        for pattern in SECRET_PATTERNS:
            if pattern.search(diff.stdout.encode("utf-8", errors="replace")):
                hits.append(pattern.pattern.decode("ascii", errors="replace"))
        return hits

    def _commit_candidate(self, item: dict[str, Any]) -> str:
        status = self.git_required("status", "--porcelain")
        if status:
            self.git_required("add", "--all")
            check = self.git("-c", "core.whitespace=cr-at-eol", "diff", "--cached", "--check")
            if check.returncode:
                detail = (check.stderr or check.stdout).strip()
                self.git("reset")
                raise ControllerError(f"Staged diff has whitespace errors: {detail}")
            hits = self.staged_secret_scan()
            if hits:
                self.git("reset")
                raise ControllerError("Staged diff matched credential patterns; publication blocked.")
            message = f"Update {item['id']:03d}: {item['title']}"
            body = (
                f"Implements Fixture Doctor update {item['id']:03d} (v{item['version']}).\n\n"
                f"Category: {item['category']} | Priority: {item['priority']}\n\n"
                "Local verification passed before this commit was published as a candidate."
            )
            result = self.git("commit", "-m", message, "-m", body)
            if result.returncode:
                detail = (result.stderr or result.stdout).strip()
                raise ControllerError(f"Git commit failed: {detail}")
        ahead = self.git_required("rev-list", "--count", f"{self.config.base_branch}..HEAD")
        if int(ahead or "0") == 0:
            raise ControllerError("No commits are ahead of the base branch; nothing to publish.")
        return self.git_required("rev-parse", "HEAD")

    def pr_body(self, item: dict[str, Any]) -> str:
        verification = item.get("local_verification") or {}
        checks = "\n".join(
            f"- {check['name']}: {check['status']} (exit {check['exit_code']})"
            for check in verification.get("checks", [])
        ) or "- No local checks recorded."
        return (
            f"## Fixture Doctor update {item['id']:03d}\n\n"
            f"**Version:** {item['version']}  \n**Category:** {item['category']}  \n**Priority:** {item['priority']}\n\n"
            f"### {item['title']}\n\n"
            f"{item.get('objective', '')}\n\n"
            f"### Local verification\n\n{checks}\n\n"
            "Required GitHub checks must pass before this pull request is merged. "
            "Do not bypass branch protection."
        )

    def _fail_publish(self, item: dict[str, Any], message: str) -> int:
        self.fail_update(item, message, publication_failed_at=self.now_iso())
        self.emit({"update": item["id"], "status": "FAILED", "error": message},
                  f"Update {item['id']:03d} publication FAILED: {message}")
        return PUBLICATION_FAILED_EXIT

    def _publish(self, item: dict[str, Any], *, dry_run: bool = False) -> int:
        if item["status"] == "PLANNED":
            raise ControllerError(f"Update {item['id']:03d} has not been implemented or verified.")
        blockers = self.publication_blockers(item)
        if blockers:
            message = "; ".join(blockers)
            item["blocked_reason"] = message
            self.save()
            self.audit("publish_blocked", update=item["id"], blockers=blockers)
            self.emit({"update": item["id"], "blocked": blockers},
                      f"Publication of update {item['id']:03d} is blocked:\n" + "\n".join(f"- {entry}" for entry in blockers))
            return 5
        if dry_run:
            self.emit({"update": item["id"], "dry_run": True, "branch": item.get("branch")},
                      f"DRY RUN: update {item['id']:03d} is eligible to be committed, pushed and opened as a PR.")
            return 0
        gh = self.resolve_gh_required()
        try:
            if item["status"] == "MERGED":
                code = self.post_verify(item, gh)
                return 0 if code == 0 else PUBLICATION_FAILED_EXIT
            if item["status"] == "LOCAL_TESTS_PASSED":
                current = self.git_required("rev-parse", "--abbrev-ref", "HEAD")
                expected = item.get("branch") or branch_name(item)
                if current != expected:
                    raise ControllerError(f"Checked-out branch {current!r} does not match update branch {expected!r}.")
                item["branch"] = expected
                commit = self._commit_candidate(item)
                item["commit"] = commit
                self.save()
                pushed = self.git("push", "--set-upstream", self.config.remote, expected, timeout=600)
                if pushed.returncode:
                    detail = (pushed.stderr or pushed.stdout).strip()
                    raise ControllerError(f"Git push failed: {detail}")
                self.transition(item, "PUSHED", pushed_at=self.now_iso())
                self.save()
                self.audit("branch_pushed", update=item["id"], branch=expected, commit=commit)
            if item["status"] == "PUSHED":
                existing = self.runner(
                    [gh, "pr", "list", "--head", item["branch"], "--state", "open", "--limit", "1",
                     "--json", "url,number"],
                    self.root, 120, None,
                )
                pr = None
                if existing.returncode == 0 and existing.stdout.strip():
                    with contextlib.suppress(ValueError):
                        parsed = json.loads(existing.stdout)
                        if parsed:
                            pr = parsed[0]
                if pr is None:
                    created = self.runner(
                        [gh, "pr", "create", "--base", self.config.base_branch, "--head", item["branch"],
                         "--title", f"Update {item['id']:03d}: {item['title']}",
                         "--body", self.pr_body(item)],
                        self.root, 120, None,
                    )
                    if created.returncode:
                        detail = (created.stderr or created.stdout).strip()
                        raise ControllerError(f"GitHub pull request creation failed: {detail}")
                    url = next((line.strip() for line in reversed(created.stdout.splitlines())
                                if line.strip().startswith("https://")), "")
                    match = re.search(r"/pull/(\d+)", url)
                    pr = {"url": url, "number": int(match.group(1)) if match else None}
                if not pr.get("url"):
                    raise ControllerError("GitHub CLI did not return a pull request URL.")
                self.transition(item, "AWAITING_REVIEW", pr_url=pr["url"], pr_number=pr.get("number"))
                self.save()
                self.audit("pull_request_ready", update=item["id"], pr_url=pr["url"])
            if item["status"] == "AWAITING_REVIEW":
                code = self.monitor_checks(item, gh)
                if code != 0:
                    item["publication_failed_at"] = self.now_iso()
                    self.save()
                    return PUBLICATION_FAILED_EXIT
            if item["status"] == "CI_PASSED" and self.config.auto_merge:
                code = self.merge_and_verify(item, gh)
                if code != 0:
                    return PUBLICATION_FAILED_EXIT
            if item["status"] == "POST_RELEASE_VERIFIED":
                return 0
            if item["status"] == "CI_PASSED":
                item["blocked_reason"] = "Required GitHub checks passed; awaiting human review and merge."
                self.save()
                self.emit({"update": item["id"], "status": item["status"], "pr_url": item["pr_url"]},
                          f"Update {item['id']:03d} CI_PASSED. Awaiting review/merge at {item['pr_url']}.")
                return 0
            self.emit({"update": item["id"], "status": item["status"], "pr_url": item.get("pr_url")},
                      f"Update {item['id']:03d} is {item['status']}.")
            return 0
        except ControllerError as error:
            return self._fail_publish(item, str(error))

    def monitor_checks(self, item: dict[str, Any], gh: str) -> int:
        deadline = self.monotonic() + self.config.ci_timeout_seconds
        last_error = "Required GitHub checks have not been reported yet."
        required = set(self.fetch_required_checks(gh))
        while True:
            result = self.runner(
                [gh, "pr", "checks", str(item.get("pr_number") or item["pr_url"]), "--required",
                 "--json", "name,state,bucket,link"],
                self.root, 120, None,
            )
            entries = None
            if result.stdout.strip().startswith("["):
                with contextlib.suppress(ValueError):
                    entries = json.loads(result.stdout)
            if isinstance(entries, list):
                entries = [entry for entry in entries if isinstance(entry, dict)]
                names = {str(entry.get("name")) for entry in entries}
                missing = sorted(required - names)
                failed = [entry for entry in entries
                          if entry.get("bucket") in {"fail", "cancel", "cancelling", "timed_out", "action_required"}]
                skipped = [entry for entry in entries if entry.get("bucket") in {"skipping", "skipped"}]
                if failed or skipped:
                    bad = failed + skipped
                    bad_names = ", ".join(str(entry.get("name")) for entry in bad)
                    reason = "failed or skipped" if skipped else "failed"
                    self.fail_update(item, f"Required GitHub checks {reason}: {bad_names}",
                                     github_verification={"passed": False, "checks": entries,
                                                          "verified_at": self.now_iso()})
                    self.emit({"update": item["id"], "status": "FAILED", "failed_checks": bad_names},
                              f"Update {item['id']:03d} FAILED required GitHub checks ({reason}): {bad_names}")
                    return 1
                if entries and not missing and all(entry.get("bucket") == "pass" for entry in entries):
                    self.transition(item, "CI_PASSED", ci_verified_at=self.now_iso(),
                                    github_verification={"passed": True, "checks": entries,
                                                         "verified_at": self.now_iso()},
                                    blocked_reason=None)
                    self.save()
                    self.audit("ci_passed", update=item["id"], checks=len(entries))
                    return 0
                if not entries:
                    last_error = "No required GitHub checks were reported for this pull request."
                elif missing:
                    last_error = "Waiting for missing required checks: " + ", ".join(missing)
                else:
                    pending = [str(entry.get("name")) for entry in entries
                               if entry.get("bucket") != "pass"]
                    last_error = "Waiting for required checks: " + (", ".join(pending) or "not all passed")
            else:
                last_error = "Could not parse required GitHub checks: " + (result.stderr or result.stdout).strip()[:300]
            now = self.monotonic()
            if now >= deadline:
                self.fail_update(item, "CI verification failed or timed out: " + last_error)
                self.emit({"update": item["id"], "status": "FAILED", "error": last_error},
                          f"Update {item['id']:03d} failed CI verification: {last_error}")
                return 1
            self.sleep(min(self.config.ci_poll_seconds, max(0.0, deadline - now)))

    def merge_and_verify(self, item: dict[str, Any], gh: str) -> int:
        try:
            merged = self.runner(
                [gh, "pr", "merge", str(item.get("pr_number") or item["pr_url"]), "--squash", "--delete-branch",
                 "--match-head-commit", str(item["commit"])],
                self.root, 600, None,
            )
            if merged.returncode:
                detail = (merged.stderr or merged.stdout).strip()
                raise ControllerError(f"GitHub merge failed (branch protection was not bypassed): {detail}")
            view = self.runner(
                [gh, "pr", "view", str(item.get("pr_number") or item["pr_url"]),
                 "--json", "state,mergeCommit,url"],
                self.root, 120, None,
            )
            if view.returncode:
                raise ControllerError("Could not read pull request merge commit after merge.")
            data = json.loads(view.stdout)
            merge_commit = (data.get("mergeCommit") or {}).get("oid")
            if data.get("state") != "MERGED" or not merge_commit:
                raise ControllerError("Pull request is not reported as MERGED with a merge commit.")
            self.transition(item, "MERGED", merged_at=self.now_iso(), commit=merge_commit)
            self.save()
            self.audit("merged", update=item["id"], merge_commit=merge_commit, pr_url=item["pr_url"])
            self.emit({"update": item["id"], "status": "MERGED", "merge_commit": merge_commit},
                      f"Update {item['id']:03d} merged at {merge_commit}.")
            return self.post_verify(item, gh)
        except (ControllerError, ValueError) as error:
            return self._fail_publish(item, str(error))

    def sync_base_branch(self) -> None:
        fetched = self.git("fetch", self.config.remote, self.config.base_branch, timeout=600)
        if fetched.returncode:
            detail = (fetched.stderr or fetched.stdout).strip()
            raise ControllerError(f"Could not fetch {self.config.remote}/{self.config.base_branch}: {detail}")
        current = self.git_required("rev-parse", "--abbrev-ref", "HEAD")
        if current != self.config.base_branch:
            self.git_required("switch", self.config.base_branch)
        self.git_required("merge", "--ff-only", f"{self.config.remote}/{self.config.base_branch}")

    def wait_for_commit_runs(self, item: dict[str, Any], gh: str, branch: str, label: str) -> list[dict[str, Any]]:
        deadline = self.monotonic() + self.config.ci_timeout_seconds
        commit = str(item["commit"])
        last_error = f"No GitHub Actions runs have been reported for {label}."
        while True:
            result = self.runner(
                [gh, "run", "list", "--commit", commit, "--limit", "30",
                 "--json", "databaseId,status,conclusion,url,workflowName,headBranch,headSha,event"],
                self.root, 120, None,
            )
            runs = None
            if result.returncode == 0 and result.stdout.strip().startswith("["):
                with contextlib.suppress(ValueError):
                    runs = json.loads(result.stdout)
            if isinstance(runs, list):
                matching = [run for run in runs if isinstance(run, dict)
                            and run.get("headSha") == commit and run.get("headBranch") == branch]
                if matching:
                    completed = [run for run in matching if run.get("status") == "completed"]
                    failed = [run for run in completed if run.get("conclusion") != "success"]
                    if failed:
                        names = ", ".join(str(run.get("workflowName") or run.get("url")) for run in failed)
                        reasons = ", ".join(str(run.get("conclusion")) for run in failed)
                        raise ControllerError(f"GitHub Actions runs for {label} did not succeed ({reasons}): {names}")
                    pending = [run for run in matching if run.get("status") != "completed"]
                    if not pending and completed:
                        return matching
                    last_error = f"Waiting for {len(pending)} GitHub Actions run(s) for {label}."
                else:
                    last_error = f"No GitHub Actions runs were reported for {label} ({branch} at {commit[:12]})."
            else:
                detail = (result.stderr or result.stdout).strip()[:300]
                last_error = f"Could not list GitHub Actions runs for {label}: {detail}"
            now = self.monotonic()
            if now >= deadline:
                raise ControllerError("Post-release verification timed out: " + last_error)
            self.sleep(min(self.config.ci_poll_seconds, max(0.0, deadline - now)))

    def verify_release(self, tag: str, version: str, commit: str, gh: str) -> dict[str, Any]:
        slug = self.github_slug()
        viewed = self.runner(
            [gh, "release", "view", tag, "--json",
             "tagName,targetCommitish,name,url,isDraft,isPrerelease,assets,publishedAt"],
            self.root, 120, None,
        )
        if viewed.returncode:
            detail = (viewed.stderr or viewed.stdout).strip()[:300]
            raise ControllerError(f"Could not verify GitHub release {tag}: {detail}")
        try:
            data = json.loads(viewed.stdout)
        except ValueError as error:
            raise ControllerError(f"Could not parse GitHub release {tag} response.") from error
        if not isinstance(data, dict) or data.get("tagName") != tag or data.get("isDraft") or data.get("isPrerelease"):
            raise ControllerError(f"GitHub release {tag} is not a published non-draft release of the expected version.")
        expected_assets = {
            f"fixture_doctor-{version}-py3-none-any.whl",
            f"fixture_doctor-{version}.tar.gz",
            f"fixture-doctor-v{version}-source.zip",
            "SHA256SUMS.txt",
        }
        assets = data.get("assets")
        if not isinstance(assets, list):
            raise ControllerError(f"GitHub release {tag} has no readable asset list.")
        present = {asset.get("name") for asset in assets if isinstance(asset, dict) and asset.get("state") == "uploaded"}
        missing = sorted(expected_assets - present)
        if missing:
            raise ControllerError(f"GitHub release {tag} is missing uploaded asset(s): {', '.join(missing)}")
        ref = self.runner(
            [gh, "api", f"repos/{slug}/commits/{tag}", "--jq", ".sha"],
            self.root, 120, None,
        )
        if ref.returncode:
            raise ControllerError(f"Could not verify the commit for release tag {tag}.")
        tagged_commit = ref.stdout.strip()
        if tagged_commit != commit:
            raise ControllerError(f"Release tag {tag} points to {tagged_commit or 'unknown'}, expected {commit}.")
        url = data.get("url")
        if not isinstance(url, str) or not url.startswith("https://github.com/"):
            raise ControllerError(f"GitHub release {tag} did not report a valid URL.")
        return {"tag": tag, "version": version, "url": url, "name": data.get("name"),
                "commit": tagged_commit, "assets": sorted(expected_assets),
                "published_at": data.get("publishedAt")}

    def ensure_release(self, item: dict[str, Any], gh: str) -> dict[str, Any]:
        version = str(item["version"])
        tag = f"v{version}"
        commit = str(item["commit"])
        existing = self.runner(
            [gh, "release", "view", tag, "--json", "tagName,url,isDraft,isPrerelease,publishedAt"],
            self.root, 120, None,
        )
        if existing.returncode == 0:
            release = self.verify_release(tag, version, commit, gh)
            item["release_url"] = release["url"]
            item["release_tag"] = tag
            item["release_assets"] = release["assets"]
            self.save()
            self.audit("release_already_exists", update=item["id"], tag=tag, url=release["url"])
            return release
        detail = (existing.stderr or existing.stdout).strip()
        if "not found" not in detail.lower() and "404" not in detail:
            raise ControllerError(f"Could not check whether release {tag} already exists: {detail[:300]}")
        remote_tag = self.runner([ "git", "-C", str(self.root), "ls-remote", "--tags", self.config.remote,
                                   f"refs/tags/{tag}"], self.root, 120, None)
        if remote_tag.returncode:
            raise ControllerError(f"Could not check whether tag {tag} already exists on {self.config.remote}.")
        if remote_tag.stdout.strip():
            raise ControllerError(f"Tag {tag} already exists without a verified release; refusing to overwrite or reuse it.")
        local_tag = self.git("rev-parse", "--verify", "--quiet", f"refs/tags/{tag}")
        if local_tag.returncode == 0:
            raise ControllerError(f"Local tag {tag} already exists; refusing to reuse it.")
        assets_dir = self.root / "artifacts" / "releases" / tag
        build = self.runner(
            [sys.executable, str(self.root / "automation" / "check_release.py"), "release-assets",
             version, commit, str(assets_dir)],
            self.root, 900, None,
        )
        if build.returncode:
            detail = (build.stderr or build.stdout).strip()[-1200:]
            raise ControllerError(f"Release asset build failed: {detail}")
        try:
            manifest = json.loads(build.stdout)
            files = [str(path) for path in manifest["files"]]
        except (ValueError, KeyError, TypeError) as error:
            raise ControllerError("Release asset build did not return a valid manifest.") from error
        if any(not Path(path).is_file() for path in files):
            raise ControllerError("Release asset build did not produce every expected file.")
        notes_path = self.root / "RELEASE_NOTES.md"
        if not notes_path.is_file():
            raise ControllerError("RELEASE_NOTES.md is missing; cannot publish release notes.")
        created = self.runner(
            [gh, "release", "create", tag, "--target", commit, "--title", f"Fixture Doctor {tag}",
             "--notes-file", str(notes_path), *files],
            self.root, 600, None,
        )
        if created.returncode:
            detail = (created.stderr or created.stdout).strip()[-1200:]
            raise ControllerError(f"GitHub release creation failed: {detail}")
        release = self.verify_release(tag, version, commit, gh)
        item["release_url"] = release["url"]
        item["release_tag"] = tag
        item["release_assets"] = release["assets"]
        self.save()
        self.audit("release_created", update=item["id"], tag=tag, url=release["url"], commit=commit)
        self.emit({"update": item["id"], "release_url": release["url"], "tag": tag},
                  f"Update {item['id']:03d} released at {release['url']}.")
        return release

    def post_verify(self, item: dict[str, Any], gh: str) -> int:
        if item["status"] == "POST_RELEASE_VERIFIED":
            self.emit({"update": item["id"], "status": "POST_RELEASE_VERIFIED"},
                      f"Update {item['id']:03d} is already POST_RELEASE_VERIFIED.")
            return 0
        tag = f"v{item['version']}"
        try:
            self.sync_base_branch()
            main_runs = self.wait_for_commit_runs(item, gh, self.config.base_branch, "main branch CI")
            self.audit("main_ci_verified", update=item["id"], commit=item["commit"], runs=len(main_runs))
            release = self.ensure_release(item, gh)
            tag_runs = self.wait_for_commit_runs(item, gh, tag, f"release tag {tag} CI")
            timestamp = self.now_iso()
            deployment = {
                "status": "VERIFIED", "verified_at": timestamp, "release": release,
                "main_runs": main_runs, "tag_runs": tag_runs,
            }
            self.transition(item, "POST_RELEASE_VERIFIED", completed_at=timestamp,
                            deployment_result=deployment, error=None, blocked_reason=None,
                            publication_failed_at=None)
            self.save()
            self.audit("post_release_verified", update=item["id"], merge_commit=item["commit"],
                       release_url=release["url"], main_runs=len(main_runs), tag_runs=len(tag_runs))
            self.emit({"update": item["id"], "status": "POST_RELEASE_VERIFIED", "release_url": release["url"],
                       "main_runs": len(main_runs), "tag_runs": len(tag_runs)},
                      f"Update {item['id']:03d} POST_RELEASE_VERIFIED; release {release['url']} and "
                      f"{len(main_runs) + len(tag_runs)} GitHub Actions run(s) succeeded.")
            return 0
        except (ControllerError, ValueError) as error:
            self.fail_update(item, str(error), publication_failed_at=self.now_iso())
            self.emit({"update": item["id"], "status": "FAILED", "error": str(error)},
                      f"Post-release verification FAILED for update {item['id']:03d}: {error}")
            return 1

    # ----- command: verify/publish ------------------------------------------------
    def select_for_verification(self, update_id: int | None) -> dict[str, Any]:
        if update_id is not None:
            item = self.select_update(update_id)
            assert item is not None
            if item["status"] not in {"IN_PROGRESS", "IMPLEMENTED", "LOCAL_TESTS_PASSED", "FAILED"}:
                raise ControllerError(f"Update {update_id:03d} is {item['status']}; it cannot be verified now.")
            return item
        candidates = [item for item in self.state["updates"]
                      if item["status"] in {"IN_PROGRESS", "IMPLEMENTED"}]
        if not candidates:
            raise ControllerError("No update is IN_PROGRESS or IMPLEMENTED. Start an attempt first.")
        return max(candidates, key=lambda item: item["id"])

    def cmd_verify(self, update_id: int | None = None, dry_run: bool = False) -> int:
        with self.lock():
            item = self.select_for_verification(update_id)
            run_id = self.begin_run_dir()
            passed, result = self.verify_update(item, run_id, dry_run=dry_run)
            lines = [f"{'PASS' if check['status'] == 'PASS' else 'FAIL'} {check['name']} (exit {check['exit_code']})"
                     for check in result["checks"]]
            lines.append(f"Update {item['id']:03d} verification {'PASSED' if passed else 'FAILED'}.")
            self.emit({"update": item["id"], "passed": passed, "verification": result},
                      "\n".join(lines))
            return 0 if passed else 1

    def cmd_publish(self, update_id: int | None = None, dry_run: bool = False) -> int:
        with self.lock():
            item = self.select_update(update_id) if update_id is not None else next(
                (candidate for candidate in self.state["updates"]
                 if candidate["status"] in {"LOCAL_TESTS_PASSED", "PUSHED", "AWAITING_REVIEW", "CI_PASSED", "MERGED"}),
                None,
            )
            if item is None:
                raise ControllerError("No locally verified update is waiting for publication.")
            return self._publish(item, dry_run=dry_run)

    def cmd_post_verify(self, update_id: int) -> int:
        with self.lock():
            item = self.select_update(update_id)
            assert item is not None
            if item["status"] not in {"MERGED", "FAILED", "POST_RELEASE_VERIFIED"}:
                raise ControllerError(f"Update {update_id:03d} is {item['status']}; post-release verification requires MERGED.")
            if item["status"] == "POST_RELEASE_VERIFIED":
                self.emit({"update": update_id, "status": "POST_RELEASE_VERIFIED"},
                          f"Update {update_id:03d} is already POST_RELEASE_VERIFIED.")
                return 0
            if item["status"] == "FAILED" and not item.get("merged_at"):
                raise ControllerError("Update never reached MERGED; post-release verification is not applicable.")
            if item["status"] == "FAILED":
                item["status"] = "MERGED"
            return self.post_verify(item, self.resolve_gh_required())

    # ----- command: schedule loop ----------------------------------------------------
    def sleep_until(self, target: datetime) -> bool:
        """Sleep in short chunks; return False when a STOP file appears."""
        while not self.stop_path.exists():
            now = self.now()
            if now.tzinfo is None:
                now = now.replace(tzinfo=timezone.utc)
            remaining = (target - now).total_seconds()
            if remaining <= 0:
                return True
            self.sleep(min(remaining, 30))
        return False

    def _schedule_next_interval(self) -> None:
        now = self.now()
        self.state["last_attempt_at"] = iso_utc(now)
        self.state["next_attempt_at"] = iso_utc(
            now + timedelta(seconds=random_interval_seconds(self.rng, self.config))
        )
        self.save()
        self.audit("interval_scheduled", next_attempt_at=self.state["next_attempt_at"])

    def _campaign_complete(self, iterations: int) -> bool:
        verified = self.verified_release_count()
        if verified < self.config.max_updates:
            return False
        self.state["next_attempt_at"] = None
        self.save()
        self.audit("campaign_complete", verified_releases=verified,
                   max_updates=self.config.max_updates, iterations=iterations)
        self.emit(
            {"campaign_complete": True, "verified_releases": verified,
             "max_updates": self.config.max_updates, "iterations": iterations},
            f"Campaign complete: {verified} verified release(s) reached the configured limit of "
            f"{self.config.max_updates}. Scheduler stopping.",
        )
        return True

    def _resume_pending_publication(self, item: dict[str, Any], iterations: int) -> tuple[int, bool]:
        """Finish a publication pipeline left pending by a crash or manual pause."""
        with self.lock():
            code = self._publish(item)
        if code == 0 and self._campaign_complete(iterations):
            return 0, True
        if code == 0 and item["status"] == "CI_PASSED":
            self.emit({"blocked": "awaiting_human_review", "update": item["id"],
                       "pr_url": item.get("pr_url")},
                      f"Update {item['id']:03d} passed required checks and awaits human review/merge. "
                      "Scheduler stopping so the next update is not started before this release is verified.")
            return 4, True
        if code == 0 and item["status"] == "POST_RELEASE_VERIFIED":
            self._schedule_next_interval()
            return 0, False
        if code in (5, PUBLICATION_FAILED_EXIT):
            self.audit("loop_stopped", reason="publication_failed", update=item["id"], code=code)
            return code, True
        if code != 0:
            return code, True
        return 4, True

    def cmd_run(self, *, worker: list[str] | None = None, dry_run: bool = False,
                max_iterations: int | None = None, force: bool = False,
                no_publish: bool = False) -> int:
        if max_iterations is not None and max_iterations < 1:
            raise ControllerError("--max-iterations must be at least 1.")
        if dry_run and max_iterations is None:
            max_iterations = 1
        with self.run_lock():
            return self._run_loop(worker=worker, dry_run=dry_run, max_iterations=max_iterations,
                                  force=force, no_publish=no_publish)

    def _run_loop(self, *, worker: list[str] | None, dry_run: bool,
                  max_iterations: int | None, force: bool, no_publish: bool) -> int:
        iterations = 0
        while max_iterations is None or iterations < max_iterations:
            if self.stop_path.exists():
                self.audit("loop_stopped", reason="stop_file")
                self.emit({"stopped": True}, "STOP file present; scheduler exiting safely.")
                return 0
            if self._campaign_complete(iterations):
                return 0
            unfinished = next((candidate for candidate in self.state["updates"]
                               if candidate["status"] in {"IN_PROGRESS", "IMPLEMENTED"}), None)
            if unfinished is not None:
                message = (f"Update {unfinished['id']:03d} is {unfinished['status']}; "
                           "run 'verify' to finish it or 'recover' to mark it FAILED before scheduling more work.")
                self.audit("loop_blocked_unfinished", update=unfinished["id"], status=unfinished["status"])
                self.emit({"blocked": "unfinished_update", "update": unfinished["id"],
                           "status": unfinished["status"]}, message)
                return 4
            if self.config.publish and not no_publish and not dry_run:
                pending = self.pending_publication()
                if pending is not None:
                    self.emit({"resuming_publication": pending["id"], "status": pending["status"]},
                              f"Resuming publication of update {pending['id']:03d} ({pending['status']}) "
                              "before scheduling any further update.")
                    code, stop = self._resume_pending_publication(pending, iterations)
                    if stop:
                        return code
                    continue
            now = self.now()
            window = window_for(now, self.config)
            if not window["active"]:
                if dry_run:
                    self.cmd_status()
                    return 0
                self.emit({"waiting_until": iso_utc(window["next_start"])},
                          f"Outside active window; sleeping until {iso_utc(window['next_start'])}.")
                if not self.sleep_until(window["next_start"]):
                    continue
                continue
            next_at = parse_iso(self.state.get("next_attempt_at"))
            if next_at is not None and now < next_at and not force:
                if dry_run:
                    self.emit({"waiting_until": iso_utc(next_at)},
                              f"DRY RUN: next attempt is not due until {iso_utc(next_at)}.")
                    return 0
                target = next_at
                if target >= window["end"]:
                    target = window["next_start"]
                self.emit({"waiting_until": iso_utc(target)},
                          f"Waiting until {iso_utc(target)} for the next scheduled attempt.")
                if not self.sleep_until(target):
                    continue
                continue
            work_item = self.next_work_item()
            if work_item is None:
                self.audit("loop_blocked_no_actionable")
                self.emit({"blocked": "no_actionable_update", "planned_remaining": 0},
                          "No actionable planned update remains; scheduler exiting without skipping failures.")
                return 4
            if work_item["status"] == "FAILED" and work_item.get("merged_at"):
                message = (f"Update {work_item['id']:03d} merged but post-release verification failed; "
                           "fix the issue and run 'post-verify' before scheduling more work.")
                self.audit("loop_blocked_post_release_failure", update=work_item["id"])
                self.emit({"blocked": "post_release_failed", "update": work_item["id"]}, message)
                return PUBLICATION_FAILED_EXIT
            if work_item["status"] == "FAILED" and work_item.get("publication_failed_at"):
                message = (f"Update {work_item['id']:03d} failed publication; automated scheduling is stopped. "
                           "Inspect the error and run 'retry' explicitly only after fixing the cause.")
                self.audit("loop_blocked_publication_failure", update=work_item["id"])
                self.emit({"blocked": "publication_failed", "update": work_item["id"]}, message)
                return PUBLICATION_FAILED_EXIT
            if work_item["status"] == "FAILED" and work_item["attempts"] >= self.config.max_attempts_per_update:
                message = (f"Update {work_item['id']:03d} exhausted its retry budget "
                           f"({work_item['attempts']}/{self.config.max_attempts_per_update}).")
                self.audit("loop_stopped", reason="retry_budget_exhausted", update=work_item["id"])
                self.emit({"blocked": "retry_budget_exhausted", "update": work_item["id"]}, message)
                return 1
            code = self.attempt(worker=worker, dry_run=dry_run, force=force, no_publish=no_publish)
            iterations += 1
            if dry_run:
                return code
            if code == 3:
                # No worker configured; do not pretend an attempt happened or retry every interval.
                self.emit({"blocked": "no_worker"}, "Scheduler paused because no worker command is configured.")
                return code
            if code == 4:
                self.audit("loop_stopped", reason="blocked", code=code)
                return code
            if code == PROVIDER_PAUSED_EXIT:
                self.emit({"provider_paused": True, "next_attempt_at": self.state.get("next_attempt_at")},
                          "Scheduler paused because the AI provider is unavailable; it will recheck after the "
                          "scheduled interval once the repository state is verified.")
                continue
            if code in (5, PUBLICATION_FAILED_EXIT):
                self.audit("loop_stopped", reason="publication_failed", code=code)
                return code
            if code not in (0, 1):
                return code
            if code == 1:
                failed = self.next_work_item()
                if failed is not None and failed["status"] == "FAILED" and \
                        failed["attempts"] >= self.config.max_attempts_per_update:
                    self.audit("loop_stopped", reason="retry_budget_exhausted", update=failed["id"])
                    self.emit({"blocked": "retry_budget_exhausted", "update": failed["id"],
                               "attempts": failed["attempts"]},
                              f"Update {failed['id']:03d} failed and exhausted its retry budget; scheduler stopping.")
                    return 1
                self._schedule_next_interval()
                continue
            if self.config.publish and not no_publish:
                if self._campaign_complete(iterations):
                    return 0
                pending = self.pending_publication()
                if pending is not None:
                    self.audit("loop_blocked_publication_incomplete", update=pending["id"], status=pending["status"])
                    self.emit({"blocked": "publication_incomplete", "update": pending["id"],
                               "status": pending["status"]},
                              f"Update {pending['id']:03d} is {pending['status']}; next update will not start "
                              "until this release is fully verified.")
                    return 4
            self._schedule_next_interval()
        if self.state.get("provider_paused"):
            self.emit({"iterations": iterations, "provider_paused": True,
                       "next_attempt_at": self.state.get("next_attempt_at")},
                      f"Scheduler paused after {iterations} iteration(s) because the AI provider is unavailable.")
            return PROVIDER_PAUSED_EXIT
        self.emit({"iterations": iterations}, f"Scheduler completed {iterations} iteration(s).")
        return 0


# ----- roadmap rendering --------------------------------------------------------------
def render_roadmap(roadmap: dict[str, Any]) -> str:
    categories = roadmap["categories"]
    updates = roadmap["updates"]
    lines = [
        f"# Fixture Doctor - {roadmap['total_updates']}-Update Roadmap",
        "",
        "This roadmap is the planning source for `automation/controller.py`. The machine-readable source",
        "is `automation/roadmap.json`; progress is tracked separately in `automation/update-progress.json`.",
        "Every update is a proposal until implemented, verified and (when permitted) merged. Reevaluate the",
        "remaining roadmap after each integrated update and record obsolete items rather than silently deleting them.",
        "",
        f"- Base version: `{roadmap['base_version']}`",
        f"- Target version: `{roadmap['target_version']}`",
        f"- Updates: {roadmap['total_updates']}",
        *((f"- Baseline verification: {roadmap['baseline_verified']}",) if roadmap.get("baseline_verified") else ()),
        "- Every update changes one coherent behaviour, adds tests, and keeps existing documented report schemas and exit codes compatible unless explicitly documented.",
        "",
        "## Priority definitions",
        "",
    ]
    for priority, description in roadmap["priority_definitions"].items():
        lines.append(f"- **{priority}**: {description}")
    lines += [
        "",
        "## Standard controls for every update",
        "",
        "- **Dependencies:** Python 3.12+ standard library, existing unittest suite, and GitHub Actions CI. New build/test dependencies must be pinned and optional at runtime.",
        "- **Risk assessment:** changes stay focused on the named files; platform, path, encoding and report-compatibility risks are covered by regression tests.",
        "- **Rollback:** revert the focused commit or close the pull request without merging. No schema 1 field is removed without a documented migration.",
        "- **Release gate:** local verification must pass, GitHub required checks must pass, and no publication blocker (license, repository policy or secret scan) may be bypassed.",
        "",
        "## Summary by category",
        "",
        "| Category | Focus | Updates | Range |",
        "| --- | --- | --- | --- |",
    ]
    for key, name in categories.items():
        items = [item for item in updates if item["category"] == key]
        if items:
            lines.append(f"| {key} | {name} | {len(items)} | {items[0]['version']} - {items[-1]['version']} |")
    lines.append("")
    for key, name in categories.items():
        items = [item for item in updates if item["category"] == key]
        lines += [f"## Category {key}: {name}", ""]
        for item in items:
            lines += [
                f"### {item['id']:03d} - v{item['version']} - {item['title']}",
                "",
                f"**Category:** {key} ({name}) | **Priority:** {item['priority']} | **Status:** PLANNED",
                "",
                f"- **Objective:** {item['objective']}",
                f"- **Problem being solved:** {item['problem']}",
                f"- **Expected improvement:** {item['improvement']}",
                f"- **Affected files:** {item['files']}",
                f"- **Dependencies:** {item['dependencies']}",
                f"- **Implementation plan:** {item['plan']}",
                f"- **Risk assessment:** {item['risk']}",
                f"- **Required tests:** {item['tests']}",
                f"- **Acceptance criteria:** {item['acceptance']}",
                f"- **Rollback strategy:** {item['rollback']}",
                "",
            ]
    return "\n".join(lines).rstrip() + "\n"


# ----- CLI ----------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fixture Doctor development automation controller")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1],
                        help="Repository root (default: parent of automation/)")
    parser.add_argument("--config", type=Path, default=None,
                        help="Configuration file (default: automation/config.json)")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("status", help="Show schedule, counts and next update")
    commands.add_parser("init", help="Create update-progress.json from the roadmap")
    commands.add_parser("audit", help="Validate roadmap and progress consistency")
    commands.add_parser("stop", help="Request safe shutdown before the next attempt")
    commands.add_parser("resume", help="Clear a STOP request")
    commands.add_parser("recover", help="Mark interrupted IN_PROGRESS attempts as FAILED")
    retry = commands.add_parser("retry", help="Queue a FAILED update again within its retry budget")
    retry.add_argument("id", type=int)
    verify = commands.add_parser("verify", help="Run local verification for an in-progress update")
    verify.add_argument("--update", type=int)
    verify.add_argument("--dry-run", action="store_true")
    once = commands.add_parser("once", help="Attempt one update now if inside the active window")
    once.add_argument("--update", type=int)
    once.add_argument("--dry-run", action="store_true")
    once.add_argument("--worker", help="Worker command as a shell-like string or JSON string list")
    once.add_argument("--force", action="store_true", help="Run outside the active window")
    once.add_argument("--no-publish", action="store_true")
    run = commands.add_parser("run", help="Persistent window/random-interval scheduler loop")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--worker")
    run.add_argument("--force", action="store_true")
    run.add_argument("--no-publish", action="store_true")
    run.add_argument("--max-iterations", type=int)
    publish = commands.add_parser("publish", help="Commit, push, open a PR and monitor required checks")
    publish.add_argument("--update", type=int)
    publish.add_argument("--dry-run", action="store_true")
    post = commands.add_parser("post-verify", help="Verify GitHub Actions for a merged update")
    post.add_argument("id", type=int)
    commands.add_parser("render-roadmap", help="Render automation/ROADMAP.md from roadmap.json")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = args.root.resolve()
    config_path = args.config or (root / DEFAULT_CONFIG_PATH)
    try:
        roadmap = load_roadmap(root / "automation" / ROADMAP_FILENAME)
        if args.command == "render-roadmap":
            text = render_roadmap(roadmap)
            output = root / "automation" / "ROADMAP.md"
            output.write_text(text, encoding="utf-8", newline="\n")
            print(f"Wrote {output}")
            return 0
        config = load_config(config_path)
        validate_config(config, roadmap_size=len(roadmap["updates"]))
        controller = Controller(root, config, roadmap, json_output=args.json)
        if args.command == "status":
            return controller.cmd_status()
        if args.command == "init":
            return controller.cmd_init()
        if args.command == "audit":
            return controller.cmd_audit()
        if args.command == "stop":
            return controller.cmd_stop()
        if args.command == "resume":
            return controller.cmd_resume()
        if args.command == "recover":
            return controller.cmd_recover()
        if args.command == "retry":
            return controller.cmd_retry(args.id)
        if args.command == "verify":
            return controller.cmd_verify(args.update, args.dry_run)
        if args.command == "publish":
            return controller.cmd_publish(args.update, args.dry_run)
        if args.command == "post-verify":
            return controller.cmd_post_verify(args.id)
        if args.command == "once":
            return controller.attempt(args.update, dry_run=args.dry_run, worker=parse_worker(args.worker),
                                      force=args.force, no_publish=args.no_publish)
        if args.command == "run":
            return controller.cmd_run(worker=parse_worker(args.worker), dry_run=args.dry_run,
                                      max_iterations=args.max_iterations, force=args.force,
                                      no_publish=args.no_publish)
    except ControllerError as error:
        print(f"AUTOMATION_ERROR  {error}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
