"""Tests for the persistent Fixture Doctor development controller."""

from __future__ import annotations

import contextlib
import io
import json
import random
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from automation import controller  # noqa: E402

NOW = datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)
REQUIRED_FIELDS = controller.REQUIRED_UPDATE_FIELDS


class FakeRunner:
    """Deterministic subprocess stand-in recording every call."""

    def __init__(self):
        self.calls: list[dict] = []
        self.handlers: list[tuple] = []
        # Branch creation fetches the configured base branch before creating
        # a new update branch; individual tests may override this handler.
        self.add_git(["fetch", "origin", "main"], 0)

    def add(self, predicate, result):
        self.handlers.append((predicate, result))
        return self

    def add_git(self, args_prefix, result):
        prefix = list(args_prefix)

        def predicate(command):
            args = git_args(command)
            return args is not None and args[: len(prefix)] == prefix

        return self.add(predicate, result)

    def __call__(self, command, cwd, timeout, env=None):
        command = list(command)
        self.calls.append({"command": command, "cwd": cwd, "timeout": timeout, "env": dict(env or {})})
        for predicate, result in self.handlers:
            if predicate(command):
                if callable(result):
                    result = result(command)
                if isinstance(result, controller.CommandResult):
                    return result
                if isinstance(result, tuple):
                    return controller.CommandResult(*result)
                if isinstance(result, str):
                    return controller.CommandResult(0, result, "")
                return controller.CommandResult(result)
        return controller.CommandResult(127, "", "unexpected command: " + " ".join(command))


def git_args(command):
    if command[:1] == ["git"] and len(command) >= 3 and command[1] == "-C":
        return command[3:]
    return None


def mini_roadmap(count=3):
    names = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"]
    updates = []
    for number in range(1, count + 1):
        updates.append({
            "id": number,
            "version": f"0.{58 + number}.0",
            "category": names[(number - 1) % len(names)],
            "priority": "P1" if number % 3 else "P2",
            "title": f"Update {number}",
            "objective": f"Objective {number}",
            "problem": f"Problem {number}",
            "improvement": f"Improvement {number}",
            "files": f"src/example_{number}.py",
            "dependencies": "Python 3.12+",
            "plan": f"Plan {number}",
            "risk": "Low",
            "tests": f"Test {number}",
            "acceptance": f"Acceptance {number}",
            "rollback": "Revert the commit.",
        })
    return {
        "schema_version": 1,
        "project": "fixture-doctor",
        "base_version": "0.58.0",
        "target_version": f"0.{58 + count}.0",
        "total_updates": count,
        "reevaluate_after_each_update": True,
        "categories": {key: f"Category {key}" for key in names},
        "priority_definitions": {"P0": "Critical", "P1": "High", "P2": "Normal"},
        "updates": updates,
    }


def make_config(count=3, **overrides):
    values = {
        "timezone": "UTC",
        "window_start_hour": 9,
        "window_hours": 12,
        "min_interval_minutes": 20,
        "max_interval_minutes": 60,
        "max_updates": count,
        "max_attempts_per_update": 3,
        "worker_command": None,
        "worker_timeout_seconds": 60,
        "publish": False,
        "auto_merge": False,
        "base_branch": "main",
        "remote": "origin",
        "github_cli": "gh",
        "verification": [
            {"name": "unit", "command": ["verify", "ok"], "timeout_seconds": 30},
        ],
        "blocking_files": [],
        "license_file": "LICENSE",
        "ci_poll_seconds": 5,
        "ci_timeout_seconds": 30,
        "lock_stale_seconds": 3600,
    }
    values.update(overrides)
    return controller.Config(**values)


class AutomationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / "automation").mkdir()
        (self.root / "LICENSE").write_text("MIT License\nCopyright (c) 2026 Example\n", encoding="utf-8")

    def make(self, config=None, roadmap=None, runner=None, *, now_fn=lambda: NOW, state=None,
             json_output=False):
        roadmap = roadmap or mini_roadmap()
        config = config or make_config(len(roadmap["updates"]))
        runner = runner or FakeRunner()
        return controller.Controller(
            self.root, config, roadmap, state,
            runner=runner, now_fn=now_fn, rng=random.Random(7), json_output=json_output,
        ), runner

    def make_item(self, c, status="PLANNED"):
        item = c.state["updates"][0]
        item["status"] = status
        return item

    def quiet(self):
        return contextlib.redirect_stdout(io.StringIO())

    # ----- repository assets ---------------------------------------------------------
    def protect(self, runner=None, slug="example/fixture-doctor", *, required=None,
                enforce_admins=True, approvals=0):
        runner = runner or FakeRunner()
        payload = {
            "required_status_checks": {
                "strict": True,
                "contexts": required if required is not None else ["tests (windows-latest)", "tests (ubuntu-latest)"],
            },
            "enforce_admins": {"enabled": enforce_admins},
            "required_pull_request_reviews": {"required_approving_review_count": approvals},
        }
        runner.handlers[:] = [
            pair for pair in runner.handlers if not getattr(pair[0], "_protection_handler", False)
        ]

        def predicate(cmd):
            return (len(cmd) >= 3 and cmd[0] == "gh" and cmd[1] == "api"
                    and cmd[2] == f"repos/{slug}/branches/main/protection")

        predicate._protection_handler = True
        return runner.add(predicate, (0, json.dumps(payload), ""))

    def test_shipped_roadmap_has_30_complete_updates_and_8_categories(self):
        roadmap = controller.load_roadmap(REPO_ROOT / "automation" / "roadmap.json")
        self.assertEqual([], controller.validate_roadmap(roadmap))
        self.assertEqual(30, len(roadmap["updates"]))
        self.assertEqual("0.58.0", roadmap["base_version"])
        self.assertEqual("0.88.0", roadmap["target_version"])
        self.assertEqual("0.59.0", roadmap["updates"][0]["version"])
        self.assertEqual("0.88.0", roadmap["updates"][-1]["version"])
        self.assertIn("v0.58.0", roadmap["baseline_verified"])
        self.assertEqual(list(range(1, 31)), [item["id"] for item in roadmap["updates"]])
        self.assertEqual(30, len({item["version"] for item in roadmap["updates"]}))
        self.assertEqual({"A", "C", "D", "E", "F", "G", "I", "J"}, set(roadmap["categories"]))
        for key in roadmap["categories"]:
            category_items = [item for item in roadmap["updates"] if item["category"] == key]
            self.assertGreaterEqual(len(category_items), 1, key)
        for item in roadmap["updates"]:
            for field in REQUIRED_FIELDS:
                self.assertTrue(item.get(field), f"update {item['id']} missing {field}")
            self.assertIn(item["priority"], {"P0", "P1", "P2"})
        rendered = (REPO_ROOT / "automation" / "ROADMAP.md").read_text(encoding="utf-8")
        self.assertEqual(30, rendered.count("\n### "))
        self.assertIn("- Base version: `0.58.0`", rendered)
        self.assertIn("- Target version: `0.88.0`", rendered)
        self.assertIn("v0.58.0", rendered)

    def test_shipped_config_is_valid_and_safe_by_default(self):
        config = controller.load_config(REPO_ROOT / "automation" / "config.json")
        controller.validate_config(config, roadmap_size=30)
        self.assertEqual(9, config.window_start_hour)
        self.assertEqual(12, config.window_hours)
        self.assertEqual((20, 60), (config.min_interval_minutes, config.max_interval_minutes))
        self.assertEqual(30, config.max_updates)
        self.assertTrue(config.publish)
        self.assertTrue(config.auto_merge)
        self.assertEqual(["{python}", "{root}/automation/worker.py"], config.worker_command)
        self.assertEqual("opencode/deepseek-v4.1-flash-free", config.worker_model)
        self.assertTrue(config.worker_cli)
        self.assertEqual([], config.blocking_files)
        names = [check["name"] for check in config.verification]
        self.assertEqual(["compile", "unittest", "version", "build", "clean-install", "cli-smoke", "secret-scan"], names)
        self.assertTrue(config.github_cli)

    # ----- config and time -----------------------------------------------------------
    def test_config_loader_rejects_unknown_keys_and_bad_values(self):
        path = self.root / "automation" / "config.json"
        path.write_text(json.dumps({"schema_version": 1, "unknown_key": True, "verification": []}), encoding="utf-8")
        with self.assertRaises(controller.ControllerError):
            controller.load_config(path)
        path.write_text(json.dumps({"min_interval_minutes": 61, "max_interval_minutes": 60,
                                    "verification": [{"name": "x", "command": ["true"]}]}), encoding="utf-8")
        with self.assertRaises(controller.ControllerError):
            controller.load_config(path)
        path.write_text(json.dumps({"window_start_hour": 24,
                                    "verification": [{"name": "x", "command": ["true"]}]}), encoding="utf-8")
        with self.assertRaises(controller.ControllerError):
            controller.load_config(path)
        path.write_text(json.dumps({"verification": [{"name": "x", "command": ["true"], "env": {"A": 1}}]}),
                        encoding="utf-8")
        with self.assertRaises(controller.ControllerError):
            controller.load_config(path)

    def test_config_requires_verification_and_valid_bounds(self):
        with self.assertRaises(controller.ControllerError):
            controller.validate_config(make_config(verification=[]))
        with self.assertRaises(controller.ControllerError):
            controller.validate_config(make_config(window_hours=0))
        with self.assertRaises(controller.ControllerError):
            controller.validate_config(make_config(max_updates=4), roadmap_size=3)
        with self.assertRaises(controller.ControllerError):
            controller.validate_config(make_config(verification=[{"name": "x", "command": []}]))

    def test_timezone_parsing_and_window_math(self):
        self.assertEqual(controller.parse_timezone("UTC"), timezone.utc)
        offset = controller.parse_timezone("UTC+02:00")
        self.assertEqual(offset.utcoffset(None), timedelta(hours=2))
        with self.assertRaises(controller.ControllerError):
            controller.parse_timezone("Not/AZone")
        config = make_config(timezone="UTC+02:00", window_start_hour=9, window_hours=12)
        before = controller.window_for(datetime(2026, 1, 15, 8, 59, tzinfo=offset), config)
        self.assertFalse(before["active"])
        self.assertEqual(datetime(2026, 1, 15, 9, 0, tzinfo=offset), before["next_start"])
        self.assertTrue(controller.window_for(datetime(2026, 1, 15, 9, 0, tzinfo=offset), config)["active"])
        self.assertTrue(controller.window_for(datetime(2026, 1, 15, 20, 59, tzinfo=offset), config)["active"])
        after = controller.window_for(datetime(2026, 1, 15, 21, 0, tzinfo=offset), config)
        self.assertFalse(after["active"])
        self.assertEqual(datetime(2026, 1, 16, 9, 0, tzinfo=offset), after["next_start"])

    def test_random_intervals_use_bounds_and_secure_generator(self):
        config = make_config()
        rng = random.Random(1234)
        values = [controller.random_interval_seconds(rng, config) for _ in range(200)]
        self.assertTrue(all(1200 <= value <= 3600 for value in values))
        self.assertGreater(len(set(values)), 10)
        c = controller.Controller(self.root, config, mini_roadmap(), runner=FakeRunner(),
                                  now_fn=lambda: NOW)
        self.assertIsInstance(c.rng, random.SystemRandom)

    # ----- roadmap / state / audit ---------------------------------------------------
    def test_roadmap_validation_reports_problems(self):
        roadmap = mini_roadmap()
        self.assertEqual([], controller.validate_roadmap(roadmap))
        roadmap["updates"][0]["id"] = 9
        roadmap["updates"][1]["version"] = roadmap["updates"][2]["version"]
        roadmap["updates"][2]["category"] = "Z"
        del roadmap["updates"][2]["risk"]
        issues = controller.validate_roadmap(roadmap)
        self.assertTrue(any("id=9" in issue for issue in issues))
        self.assertTrue(any("Duplicate roadmap version" in issue for issue in issues))
        self.assertTrue(any("missing field(s): risk" in issue for issue in issues))
        self.assertTrue(any("unknown category" in issue for issue in issues))

    def test_init_status_and_audit_round_trip(self):
        c, _ = self.make()
        with self.quiet():
            self.assertEqual(0, c.cmd_init())
        self.assertTrue(c.state_path.is_file())
        self.assertTrue(c.history_path.is_file())
        saved = json.loads(c.state_path.read_text(encoding="utf-8"))
        self.assertEqual(3, len(saved["updates"]))
        self.assertEqual(["PLANNED"] * 3, [item["status"] for item in saved["updates"]])
        with self.quiet():
            self.assertEqual(0, c.cmd_audit())
            self.assertEqual(0, c.cmd_status())
        with self.assertRaises(controller.ControllerError):
            c.cmd_init()

    def test_audit_detects_inconsistent_state(self):
        c, _ = self.make()
        with self.quiet():
            self.assertEqual(0, c.cmd_audit())
        item = c.state["updates"][0]
        item["status"] = "CI_PASSED"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(1, c.cmd_audit())
        self.assertIn("without local verification", out.getvalue())
        self.assertIn("without a PR URL", out.getvalue())

    def test_transitions_reject_invalid_edges(self):
        c, _ = self.make()
        item = c.state["updates"][0]
        with self.assertRaises(controller.ControllerError):
            c.transition(item, "LOCAL_TESTS_PASSED")
        c.transition(item, "IN_PROGRESS")
        self.assertEqual("IN_PROGRESS", item["status"])
        with self.assertRaises(controller.ControllerError):
            c.transition(item, "MERGED")

    # ----- local verification and failure gates --------------------------------------
    def test_verify_passes_only_when_all_checks_exit_zero(self):
        runner = FakeRunner().add(lambda cmd: cmd[:1] == ["verify"], 0)
        c, _ = self.make(runner=runner)
        item = self.make_item(c, "IMPLEMENTED")
        passed, result = c.verify_update(item, "run-verify")
        self.assertTrue(passed)
        self.assertTrue(result["passed"])
        self.assertEqual("LOCAL_TESTS_PASSED", item["status"])
        self.assertEqual("PASS", result["checks"][0]["status"])
        self.assertTrue((self.root / result["checks"][0]["log"]).is_file())
        self.assertIn(item["local_verified_at"], json.dumps(c.state))

    def test_verify_failure_blocks_success_status(self):
        runner = FakeRunner().add(lambda cmd: cmd[:1] == ["verify"], 3)
        c, _ = self.make(runner=runner)
        item = self.make_item(c, "IMPLEMENTED")
        passed, result = c.verify_update(item, "run-fail")
        self.assertFalse(passed)
        self.assertFalse(result["passed"])
        self.assertEqual("FAILED", item["status"])
        self.assertIn("Local verification failed: unit", item["error"])
        self.assertIsNone(item.get("local_verified_at"))
        self.assertEqual(result["checks"][0]["exit_code"], 3)

    def test_verification_env_tokens_expand(self):
        seen = {}

        def handler(command):
            seen["command"] = command
            return 0

        runner = FakeRunner().add(lambda cmd: cmd[:1] == ["verify"], handler)
        config = make_config(verification=[{
            "name": "unit", "command": ["verify", "{id}", "{version}"],
            "env": {"PYTHONPATH": "{src}", "BRANCH": "{branch}"},
        }])
        c, _ = self.make(config=config, runner=runner)
        item = self.make_item(c, "IMPLEMENTED")
        item["branch"] = "update/001-update-1"
        passed, _ = c.verify_update(item, "run-env")
        self.assertTrue(passed)
        worker_call = next(call for call in runner.calls if call["command"][:1] == ["verify"])
        self.assertEqual(["verify", "001", "0.59.0"], worker_call["command"])
        self.assertEqual(str(self.root / "src"), worker_call["env"]["PYTHONPATH"])
        self.assertEqual("update/001-update-1", worker_call["env"]["BRANCH"])

    # ----- attempts, dry-run, branch, worker -----------------------------------------
    def test_worker_command_parses_json_and_windows_quotes(self):
        self.assertEqual(["C:\\Tools\\worker.exe", "--flag"], controller.parse_worker('["C:\\\\Tools\\\\worker.exe", "--flag"]'))
        self.assertEqual(["worker", "--id", "001"], controller.parse_worker("worker --id 001"))
        with mock.patch.object(controller.os, "name", "nt"):
            self.assertEqual(["C:\\Program Files\\worker.exe", "--update", "001"],
                             controller.parse_worker('"C:\\Program Files\\worker.exe" --update 001'))
        with self.assertRaises(controller.ControllerError):
            controller.parse_worker("   ")
        with self.assertRaises(controller.ControllerError):
            controller.parse_worker("[]")

    def test_dry_run_and_missing_worker_do_not_mutate_state(self):
        c, runner = self.make()
        with self.quiet():
            self.assertEqual(0, c.attempt(dry_run=True))
        self.assertEqual("PLANNED", c.state["updates"][0]["status"])
        self.assertEqual(0, c.state["updates"][0]["attempts"])
        self.assertEqual([], runner.calls)
        with self.quiet():
            self.assertEqual(3, c.attempt())
        self.assertEqual("PLANNED", c.state["updates"][0]["status"])
        self.assertEqual([], runner.calls)

    def test_unfinished_update_blocks_another_attempt_and_scheduler(self):
        c, runner = self.make()
        first = c.state["updates"][0]
        first["status"] = "IMPLEMENTED"
        second = c.state["updates"][1]
        with self.quiet():
            self.assertEqual(4, c.attempt(worker=["worker.exe"]))
            self.assertEqual(4, c.attempt(dry_run=True))
            self.assertEqual(4, c.cmd_run(worker=["worker.exe"], max_iterations=3))
        self.assertEqual("IMPLEMENTED", first["status"])
        self.assertEqual("PLANNED", second["status"])
        self.assertEqual(0, second["attempts"])
        self.assertEqual([], runner.calls)

    def test_attempt_outside_window_and_with_stop_file_is_blocked(self):
        outside = datetime(2026, 1, 15, 8, 0, tzinfo=timezone.utc)
        c, runner = self.make(now_fn=lambda: outside)
        with self.quiet():
            self.assertEqual(4, c.attempt(worker=["worker"]))
        self.assertEqual("PLANNED", c.state["updates"][0]["status"])
        self.assertEqual([], runner.calls)
        inside, _ = self.make()
        with self.quiet():
            inside.cmd_stop()
        with self.quiet():
            self.assertEqual(4, inside.attempt(worker=["worker"]))
        self.assertTrue(inside.stop_path.exists())
        with self.quiet():
            inside.cmd_resume()
        self.assertFalse(inside.stop_path.exists())

    def test_attempt_success_transitions_to_local_tests_passed(self):
        runner = FakeRunner()
        runner.add_git(["status", "--porcelain"], "")
        runner.add_git(["rev-parse", "--abbrev-ref", "HEAD"], "main\n")
        runner.add_git(["show-ref", "--verify", "--quiet"], (1, "", ""))
        runner.add_git(["switch", "-c"], 0)
        runner.add(lambda cmd: cmd[:1] == ["worker.exe"], 0)
        runner.add(lambda cmd: cmd[:1] == ["verify"], 0)
        c, _ = self.make(runner=runner)
        with self.quiet():
            code = c.attempt(worker=["worker.exe", "{id}"])
        self.assertEqual(0, code)
        item = c.state["updates"][0]
        self.assertEqual("LOCAL_TESTS_PASSED", item["status"])
        self.assertEqual(1, item["attempts"])
        self.assertEqual("update/001-update-1", item["branch"])
        self.assertIn(item["branch"], json.dumps(c.state))
        worker_call = next(call for call in runner.calls if call["command"][:1] == ["worker.exe"])
        self.assertEqual(["worker.exe", "001"], worker_call["command"])
        self.assertEqual("001", worker_call["env"]["FIXTURE_DOCTOR_UPDATE_ID"])
        self.assertEqual("0.59.0", worker_call["env"]["FIXTURE_DOCTOR_VERSION"])
        self.assertNotIn("commit", [args[0] for call in runner.calls if (args := git_args(call["command"]))])
        self.assertFalse(any("publish" in call["command"] for call in runner.calls))

    def test_worker_failure_marks_update_failed(self):
        runner = FakeRunner()
        runner.add_git(["status", "--porcelain"], "")
        runner.add_git(["rev-parse", "--abbrev-ref", "HEAD"], "main\n")
        runner.add_git(["show-ref", "--verify", "--quiet"], (1, "", ""))
        runner.add_git(["switch", "-c"], 0)
        runner.add(lambda cmd: cmd[:1] == ["worker.exe"], (9, "", "boom"))
        c, _ = self.make(runner=runner)
        with self.quiet():
            code = c.attempt(worker=["worker.exe"])
        self.assertEqual(1, code)
        item = c.state["updates"][0]
        self.assertEqual("FAILED", item["status"])
        self.assertIn("code 9", item["error"])
        self.assertEqual(1, item["attempts"])
        self.assertFalse(any(call["command"][:1] == ["verify"] for call in runner.calls))

    def _provider_runner(self, result, *, status_handler=None):
        runner = FakeRunner()
        status_callable = status_handler
        if status_callable is None:
            runner.add_git(["status", "--porcelain"], "")
        else:
            runner.handlers.append((lambda cmd: git_args(cmd) == ["status", "--porcelain"], status_callable))
        runner.add_git(["rev-parse", "--abbrev-ref", "HEAD"], "main\n")
        runner.add_git(["show-ref", "--verify", "--quiet"], (1, "", ""))
        runner.add_git(["switch", "-c"], 0)
        runner.add(lambda cmd: cmd[:1] == ["worker.exe"], result)
        return runner

    def test_provider_unavailable_pauses_without_counting_attempt_or_success(self):
        runner = self._provider_runner((controller.PROVIDER_UNAVAILABLE_EXIT, "", "usage limit reached"))
        c, _ = self.make(runner=runner)
        with self.quiet():
            code = c.attempt(worker=["worker.exe"])
        self.assertEqual(controller.PROVIDER_PAUSED_EXIT, code)
        item = c.state["updates"][0]
        self.assertEqual("PLANNED", item["status"])
        self.assertEqual(0, item["attempts"])
        self.assertEqual(1, item["provider_pauses"])
        self.assertTrue(c.state["provider_paused"])
        self.assertIn("usage limit", c.state["provider_pause_reason"])
        self.assertIsNotNone(c.state["next_attempt_at"])
        counts = controller.compute_counts(c.state)
        self.assertEqual(0, counts["successful"])
        self.assertEqual(0, counts["attempted"])
        self.assertEqual([], c.audit_state())
        self.assertFalse(any(call["command"][:1] == ["verify"] for call in runner.calls))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(0, c.cmd_status())
        self.assertIn("Provider paused", out.getvalue())

    def test_provider_pause_parses_structured_worker_error_and_persists(self):
        detail = json.dumps({
            "status": "PROVIDER_UNAVAILABLE",
            "error": "429 Too Many Requests: quota exhausted for configured model",
        })
        runner = self._provider_runner((controller.PROVIDER_UNAVAILABLE_EXIT, detail, ""))
        c, _ = self.make(runner=runner)
        with self.quiet():
            code = c.attempt(worker=["worker.exe"])
        self.assertEqual(controller.PROVIDER_PAUSED_EXIT, code)
        self.assertIn("quota exhausted", c.state["provider_pause_reason"])
        self.assertNotEqual("}", c.state["provider_pause_reason"][-1:])
        reloaded = controller.Controller(
            self.root, c.config, mini_roadmap(), runner=FakeRunner(), now_fn=lambda: NOW,
            rng=random.Random(7),
        )
        self.assertTrue(reloaded.state["provider_paused"])
        self.assertEqual(c.state["provider_pause_reason"], reloaded.state["provider_pause_reason"])
        self.assertEqual("PLANNED", reloaded.state["updates"][0]["status"])
        self.assertEqual(0, reloaded.state["updates"][0]["attempts"])
        self.assertIsNotNone(reloaded.state["next_attempt_at"])
        self.assertEqual([], reloaded.audit_state())

    def test_controller_bookkeeping_is_not_treated_as_dirty_source(self):
        state_status = " M automation/update-progress.json\n M automation/UPDATE_HISTORY.md\n"
        runner = FakeRunner()
        runner.add_git(["status", "--porcelain"], state_status)
        c, _ = self.make(runner=runner)
        c.ensure_clean()
        self.assertEqual([], controller.source_changed_files(state_status))
        self.assertEqual(
            ["src/partial.py"],
            controller.source_changed_files(state_status + " M src/partial.py\n"),
        )

        dirty_runner = FakeRunner()
        dirty_runner.add_git(["status", "--porcelain"], state_status + " M src/partial.py\n")
        dirty, _ = self.make(runner=dirty_runner)
        with self.assertRaises(controller.ControllerError):
            dirty.ensure_clean()

        pause_runner = self._provider_runner(
            (controller.PROVIDER_UNAVAILABLE_EXIT, "", "usage limit reached"),
            status_handler=lambda cmd: controller.CommandResult(0, state_status, ""),
        )
        paused, _ = self.make(runner=pause_runner)
        with self.quiet():
            code = paused.attempt(worker=["worker.exe"])
        self.assertEqual(controller.PROVIDER_PAUSED_EXIT, code)
        item = paused.state["updates"][0]
        self.assertEqual("PLANNED", item["status"])
        self.assertEqual(0, item["attempts"])
        self.assertTrue(paused.state["provider_paused"])

    def test_paused_dirty_worktree_is_refused_before_worker_call(self):
        runner = FakeRunner()
        runner.add_git(["status", "--porcelain"], " M src/partial.py\n")
        c, _ = self.make(runner=runner)
        c.state.update(provider_paused=True, provider_paused_at="2026-01-15T09:00:00Z",
                       provider_pause_reason="AI provider unavailable: quota")
        with self.quiet():
            code = c.attempt(worker=["worker.exe"])
        self.assertEqual(controller.PROVIDER_PAUSED_EXIT, code)
        self.assertEqual("PLANNED", c.state["updates"][0]["status"])
        self.assertEqual(0, c.state["updates"][0]["attempts"])
        self.assertTrue(c.state["provider_paused"])
        self.assertFalse(any(call["command"][:1] == ["worker.exe"] for call in runner.calls))

    def test_provider_unavailable_with_partial_changes_fails_and_pauses(self):
        calls = {"count": 0}

        def status(cmd):
            calls["count"] += 1
            return "" if calls["count"] == 1 else " M src/partial.py\n"

        runner = self._provider_runner(
            (controller.PROVIDER_UNAVAILABLE_EXIT, "", "rate limit"),
            status_handler=status,
        )
        c, _ = self.make(runner=runner)
        with self.quiet():
            code = c.attempt(worker=["worker.exe"])
        self.assertEqual(controller.PROVIDER_PAUSED_EXIT, code)
        item = c.state["updates"][0]
        self.assertEqual("FAILED", item["status"])
        self.assertIn("preserved", item["error"])
        self.assertTrue(c.state["provider_paused"])
        self.assertEqual(0, controller.compute_counts(c.state)["successful"])
        self.assertEqual([], c.audit_state())

    def test_scheduler_stops_and_reports_provider_pause(self):
        runner = self._provider_runner((controller.PROVIDER_UNAVAILABLE_EXIT, "", "quota exceeded"))
        c, _ = self.make(runner=runner)
        with self.quiet():
            code = c.cmd_run(worker=["worker.exe"], max_iterations=1)
        self.assertEqual(controller.PROVIDER_PAUSED_EXIT, code)
        self.assertTrue(c.state["provider_paused"])
        self.assertEqual("PLANNED", c.state["updates"][0]["status"])
        self.assertEqual(0, c.state["updates"][0]["attempts"])
        self.assertIsNotNone(c.state["next_attempt_at"])

    def test_successful_attempt_after_provider_pause_clears_pause(self):
        runner = FakeRunner()
        runner.add_git(["status", "--porcelain"], "")
        runner.add_git(["rev-parse", "--abbrev-ref", "HEAD"], "update/001-update-1\n")
        runner.add(lambda cmd: cmd[:1] == ["worker.exe"], 0)
        runner.add(lambda cmd: cmd[:1] == ["verify"], 0)
        c, _ = self.make(runner=runner)
        item = c.state["updates"][0]
        item.update(status="PLANNED", attempts=0, branch="update/001-update-1", provider_pauses=1)
        c.state.update(provider_paused=True, provider_paused_at="2026-01-15T09:00:00Z",
                       provider_pause_reason="AI provider unavailable: quota")
        with self.quiet():
            self.assertEqual(0, c.attempt(worker=["worker.exe"]))
        self.assertEqual("LOCAL_TESTS_PASSED", item["status"])
        self.assertEqual(1, item["attempts"])
        self.assertFalse(c.state["provider_paused"])
        self.assertIsNone(c.state["provider_pause_reason"])
        self.assertEqual(1, controller.compute_counts(c.state)["successful"])

    # ----- publication blockers and dry-run publish ----------------------------------
    def test_publication_blockers_detect_placeholders_and_missing_metadata(self):
        runner = FakeRunner().add_git(["remote", "get-url"], (2, "", "no remote"))
        c, _ = self.make(runner=runner)
        (self.root / "LICENSE").write_text("MIT\nCopyright (c) [year] [copyright holder]\n", encoding="utf-8")
        (self.root / "automation" / "PUBLICATION-STATUS.md").write_text("pending\n", encoding="utf-8")
        config = make_config(publish=True, blocking_files=["automation/PUBLICATION-STATUS.md"])
        c, _ = self.make(config=config, runner=runner)
        item = self.make_item(c, "LOCAL_TESTS_PASSED")
        item["branch"] = "update/001-update-1"
        with mock.patch.object(controller, "resolve_gh", return_value=None):
            blockers = c.publication_blockers(item)
        joined = "\n".join(blockers)
        self.assertIn("License file still contains placeholders", joined)
        self.assertIn("Publication blocker file exists", joined)
        self.assertIn("not configured", joined)
        self.assertIn("GitHub CLI (gh) was not found", joined)

    def test_publish_dry_run_gate_and_clean_blockers(self):
        config = make_config(publish=True)
        runner = FakeRunner()
        runner.add_git(["remote", "get-url", "origin"], "https://github.com/example/fixture-doctor.git\n")
        runner.add_git(["rev-parse", "--abbrev-ref", "HEAD"], "update/001-update-1\n")
        runner.add(lambda cmd: cmd[:1] == ["gh"] and cmd[1:2] == ["auth"], 0)
        self.protect(runner)
        c, _ = self.make(config=config, runner=runner)
        item = self.make_item(c, "LOCAL_TESTS_PASSED")
        item["branch"] = "update/001-update-1"
        with mock.patch.object(controller, "resolve_gh", return_value="gh"):
            with self.quiet():
                self.assertEqual(0, c.cmd_publish(1, dry_run=True))
        self.assertEqual("LOCAL_TESTS_PASSED", item["status"])
        self.assertFalse(any("push" in call["command"] or "commit" in call["command"] for call in runner.calls))
        (self.root / "LICENSE").write_text("MIT\nCopyright (c) [year] [copyright holder]\n", encoding="utf-8")
        with mock.patch.object(controller, "resolve_gh", return_value="gh"):
            with self.quiet():
                self.assertEqual(5, c.cmd_publish(1, dry_run=True))
        self.assertEqual("LOCAL_TESTS_PASSED", item["status"])
        self.assertIn("placeholders", item["blocked_reason"])

    # ----- GitHub checks, merge and post-release verification ------------------------
    def test_ci_monitor_waits_for_pending_then_passes(self):
        clock = [0.0]
        responses = [
            json.dumps([{"name": "tests", "bucket": "pending", "state": "PENDING"}]),
            json.dumps([{"name": "tests", "bucket": "pass", "state": "SUCCESS"}]),
        ]
        runner = FakeRunner().add(lambda cmd: cmd[:3] == ["gh", "pr", "checks"],
                                  lambda cmd: controller.CommandResult(0, responses.pop(0), ""))
        config = make_config()
        c = controller.Controller(
            self.root, config, mini_roadmap(), runner=runner, now_fn=lambda: NOW,
            monotonic_fn=lambda: clock[0], sleeper=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
        )
        item = self.make_item(c, "AWAITING_REVIEW")
        item.update(pr_number=7, pr_url="https://github.com/example/repo/pull/7")
        c.required_checks_cache = ["tests"]
        with self.quiet():
            self.assertEqual(0, c.monitor_checks(item, "gh"))
        self.assertEqual("CI_PASSED", item["status"])
        self.assertTrue(item["github_verification"]["passed"])
        self.assertEqual(0, len(responses))
        self.assertEqual(2, len(runner.calls))
        self.assertEqual(5.0, clock[0])

    def test_ci_monitor_fails_on_failing_required_check(self):
        runner = FakeRunner().add(
            lambda cmd: cmd[:3] == ["gh", "pr", "checks"],
            controller.CommandResult(0, json.dumps([{"name": "lint", "bucket": "fail", "state": "FAILURE"}]), ""),
        )
        c, _ = self.make(runner=runner)
        item = self.make_item(c, "AWAITING_REVIEW")
        item.update(pr_number=7, pr_url="https://github.com/example/repo/pull/7")
        c.required_checks_cache = ["lint"]
        with self.quiet():
            self.assertEqual(1, c.monitor_checks(item, "gh"))
        self.assertEqual("FAILED", item["status"])
        self.assertIn("Required GitHub checks failed: lint", item["error"])
        self.assertNotEqual("CI_PASSED", item["status"])

    def test_ci_monitor_times_out_when_no_checks_report(self):
        clock = [0.0]
        runner = FakeRunner().add(
            lambda cmd: cmd[:3] == ["gh", "pr", "checks"],
            controller.CommandResult(0, "[]", ""),
        )
        config = make_config(ci_poll_seconds=5, ci_timeout_seconds=12)
        c = controller.Controller(
            self.root, config, mini_roadmap(), runner=runner, now_fn=lambda: NOW,
            monotonic_fn=lambda: clock[0], sleeper=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
        )
        item = self.make_item(c, "AWAITING_REVIEW")
        item.update(pr_number=7, pr_url="https://github.com/example/repo/pull/7")
        c.required_checks_cache = ["tests"]
        with self.quiet():
            self.assertEqual(1, c.monitor_checks(item, "gh"))
        self.assertEqual("FAILED", item["status"])
        self.assertIn("timed out", item["error"])

    def test_auto_merge_uses_head_commit_guard_and_verifies_post_release(self):
        clock = [0.0]
        runner = FakeRunner()
        version = "0.59.0"
        tag = "v0.59.0"
        release_state = {"created": False}
        assets_dir = self.root / "artifacts" / "releases" / tag
        assets_dir.mkdir(parents=True)
        asset_names = [
            f"fixture_doctor-{version}-py3-none-any.whl",
            f"fixture_doctor-{version}.tar.gz",
            f"fixture-doctor-{tag}-source.zip",
            "SHA256SUMS.txt",
        ]
        asset_paths = []
        for name in asset_names:
            path = assets_dir / name
            path.write_text("asset\n", encoding="utf-8")
            asset_paths.append(str(path))
        (self.root / "RELEASE_NOTES.md").write_text(f"# Fixture Doctor {tag}\n\n- Test.\n", encoding="utf-8")
        runner.add(lambda cmd: cmd[:3] == ["gh", "pr", "merge"], 0)
        runner.add(lambda cmd: cmd[:3] == ["gh", "pr", "view"],
                   controller.CommandResult(0, json.dumps({
                       "state": "MERGED", "mergeCommit": {"oid": "merge123"},
                       "url": "https://github.com/example/repo/pull/7",
                   }), ""))
        runner.add(lambda cmd: cmd[:3] == ["gh", "run", "list"],
                   controller.CommandResult(0, json.dumps([
                       {"databaseId": 11, "status": "completed", "conclusion": "success",
                        "url": "https://github.com/example/repo/actions/runs/11", "workflowName": "CI",
                        "headSha": "merge123", "headBranch": "main"},
                       {"databaseId": 12, "status": "completed", "conclusion": "success",
                        "url": "https://github.com/example/repo/actions/runs/12", "workflowName": "CI",
                        "headSha": "merge123", "headBranch": tag},
                   ]), ""))
        runner.add_git(["fetch", "origin", "main"], 0)
        runner.add_git(["remote", "get-url", "origin"], "https://github.com/example/fixture-doctor.git\n")
        runner.add_git(["rev-parse", "--abbrev-ref", "HEAD"], "update/001-update-1\n")
        runner.add_git(["switch", "main"], 0)
        runner.add_git(["merge", "--ff-only", "origin/main"], 0)
        runner.add(lambda cmd: cmd[:3] == ["gh", "release", "view"],
                   lambda cmd: (1, "", "release not found") if not release_state["created"] else
                   (0, json.dumps({
                       "tagName": tag, "targetCommitish": "main", "name": f"Fixture Doctor {tag}",
                       "url": f"https://github.com/example/repo/releases/tag/{tag}",
                       "isDraft": False, "isPrerelease": False, "publishedAt": "2026-01-15T10:00:00Z",
                       "assets": [{"name": name, "state": "uploaded"} for name in asset_names],
                   }), ""))
        runner.add(lambda cmd: cmd[:3] == ["gh", "release", "create"],
                   lambda cmd: (release_state.__setitem__("created", True) or (0, "", "")))
        runner.add(lambda cmd: len(cmd) >= 3 and cmd[:2] == ["gh", "api"]
                   and str(cmd[2]).startswith("repos/example/fixture-doctor/commits/"),
                   (0, "merge123\n", ""))
        runner.add(lambda cmd: cmd[:3] == ["git", "-C", str(self.root)] and cmd[3:5] == ["ls-remote", "--tags"],
                   (0, "", ""))
        runner.add(lambda cmd: (cmd[:3] == ["git", "-C", str(self.root)]
                                and cmd[3:5] == ["rev-parse", "--verify"]), (1, "", ""))
        runner.add(lambda cmd: len(cmd) >= 2 and str(cmd[1]).endswith("check_release.py")
                   and cmd[2:3] == ["release-assets"],
                   (0, json.dumps({"files": asset_paths, "names": asset_names}), ""))
        c = controller.Controller(
            self.root, make_config(auto_merge=True), mini_roadmap(), runner=runner, now_fn=lambda: NOW,
            monotonic_fn=lambda: clock[0], sleeper=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
        )
        item = self.make_item(c, "CI_PASSED")
        item.update(pr_number=7, pr_url="https://github.com/example/repo/pull/7", commit="abc123",
                    branch="update/001-update-1")
        c.required_checks_cache = ["tests"]
        with self.quiet():
            self.assertEqual(0, c.merge_and_verify(item, "gh"), item.get("error"))
        self.assertEqual("POST_RELEASE_VERIFIED", item["status"])
        merge_call = next(call["command"] for call in runner.calls if call["command"][:3] == ["gh", "pr", "merge"])
        self.assertIn("--match-head-commit", merge_call)
        self.assertIn("abc123", merge_call)
        merged_commands = " ".join(" ".join(call["command"]) for call in runner.calls)
        self.assertNotIn("--admin", merged_commands)
        self.assertNotIn("--no-verify", merged_commands)
        self.assertTrue(item["deployment_result"]["status"] == "VERIFIED")
        self.assertEqual(f"https://github.com/example/repo/releases/tag/{tag}", item["release_url"])
        self.assertEqual(["main", tag], [run["headBranch"] for run in
                                          [item["deployment_result"]["main_runs"][0],
                                           item["deployment_result"]["tag_runs"][0]]])

    def test_merge_failure_is_not_reported_as_merged(self):
        runner = FakeRunner().add(
            lambda cmd: cmd[:3] == ["gh", "pr", "merge"],
            controller.CommandResult(1, "", "branch protection requires review"),
        )
        c, _ = self.make(runner=runner)
        item = self.make_item(c, "CI_PASSED")
        item.update(pr_number=7, pr_url="https://github.com/example/repo/pull/7", commit="abc123")
        with self.quiet():
            self.assertEqual(controller.PUBLICATION_FAILED_EXIT, c.merge_and_verify(item, "gh"))
        self.assertEqual("FAILED", item["status"])
        self.assertIsNone(item.get("merged_at"))
        self.assertIn("branch protection", item["error"])

    def test_failed_post_release_actions_mark_failed(self):
        clock = [0.0]
        runner = FakeRunner().add(
            lambda cmd: cmd[:3] == ["gh", "run", "list"],
            controller.CommandResult(0, json.dumps([{
                "databaseId": 11, "status": "completed", "conclusion": "failure",
                "url": "https://github.com/example/repo/actions/runs/11", "workflowName": "CI",
                "headSha": "merge123", "headBranch": "main",
            }]), ""),
        )
        runner.add_git(["fetch", "origin", "main"], 0)
        runner.add_git(["rev-parse", "--abbrev-ref", "HEAD"], "main\n")
        runner.add_git(["merge", "--ff-only", "origin/main"], 0)
        c = controller.Controller(
            self.root, make_config(), mini_roadmap(), runner=runner, now_fn=lambda: NOW,
            monotonic_fn=lambda: clock[0], sleeper=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
        )
        item = self.make_item(c, "MERGED")
        item.update(commit="merge123", merged_at=NOW.isoformat(), pr_url="https://github.com/example/repo/pull/7")
        with self.quiet():
            self.assertEqual(1, c.post_verify(item, "gh"))
        self.assertEqual("FAILED", item["status"])
        self.assertIn("did not succeed", item["error"])

    # ----- secret scan and commit safety ---------------------------------------------
    def test_commit_candidate_rejects_staged_secret_and_resets(self):
        token = "ghp_" + "A" * 36
        runner = FakeRunner()
        runner.add_git(["status", "--porcelain"], "?? secret.txt\n")
        runner.add_git(["add", "--all"], 0)
        runner.add(lambda cmd: git_args(cmd) is not None and git_args(cmd)[:4] == ["-c", "core.whitespace=cr-at-eol", "diff", "--cached"], 0)
        runner.add_git(["diff", "--cached", "--no-ext-diff", "--unified=0"], f"+++ b/secret.txt\n+TOKEN={token}\n")
        runner.add_git(["reset"], 0)
        c, _ = self.make(runner=runner)
        item = self.make_item(c, "LOCAL_TESTS_PASSED")
        with self.assertRaises(controller.ControllerError) as caught:
            c._commit_candidate(item)
        self.assertIn("credential patterns", str(caught.exception))
        self.assertTrue(any(call["command"][3:4] == ["reset"] for call in runner.calls))
        self.assertFalse(any(call["command"][3:4] == ["commit"] for call in runner.calls))

    # ----- retries, recovery and scheduler loop -------------------------------------
    def test_retry_budget_and_status_selection(self):
        c, _ = self.make()
        item = self.make_item(c, "FAILED")
        item.update(attempts=1, error="boom", local_verified_at="2026-01-15T09:00:00Z",
                    local_verification={"passed": True}, pr_url=None)
        with self.quiet():
            self.assertEqual(0, c.cmd_retry(1))
        self.assertEqual("LOCAL_TESTS_PASSED", item["status"])
        self.assertIsNone(item["error"])
        item.update(status="FAILED", attempts=3, error="boom")
        with self.assertRaises(controller.ControllerError):
            c.cmd_retry(1)
        item.update(status="FAILED", attempts=1, error="boom", local_verified_at=None, local_verification=None)
        with self.quiet():
            self.assertEqual(0, c.cmd_retry(1))
        self.assertEqual("PLANNED", item["status"])

    def test_recover_marks_interrupted_attempt_failed(self):
        c, _ = self.make()
        item = self.make_item(c, "IN_PROGRESS")
        with self.quiet():
            self.assertEqual(0, c.cmd_recover())
        self.assertEqual("FAILED", item["status"])
        self.assertIn("Recovered", item["error"])
        self.assertFalse(c.lock_path.exists())

    def test_run_dry_run_reports_one_planned_update(self):
        c, runner = self.make(json_output=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(0, c.cmd_run(dry_run=True, force=True))
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["dry_run"])
        self.assertEqual(1, payload["update"]["id"])
        self.assertEqual("PLANNED", payload["update"]["status"])
        self.assertEqual([], runner.calls)

    def test_run_without_worker_does_not_record_an_attempt(self):
        c, runner = self.make()
        with self.quiet():
            self.assertEqual(3, c.cmd_run(max_iterations=2))
        self.assertIsNone(c.state["last_attempt_at"])
        self.assertIsNone(c.state["next_attempt_at"])
        self.assertEqual("PLANNED", c.state["updates"][0]["status"])
        self.assertEqual(0, c.state["updates"][0]["attempts"])
        self.assertEqual([], runner.calls)

    def test_run_loop_stops_on_stop_file(self):
        c, _ = self.make()
        with self.quiet():
            c.cmd_stop()
        with self.quiet():
            self.assertEqual(0, c.cmd_run(max_iterations=5))
        self.assertEqual("PLANNED", c.state["updates"][0]["status"])

    def test_run_schedules_random_interval_and_respects_iterations(self):
        runner = FakeRunner()
        runner.add_git(["status", "--porcelain"], "")
        runner.add_git(["rev-parse", "--abbrev-ref", "HEAD"], "main\n")
        runner.add_git(["show-ref", "--verify", "--quiet"], (1, "", ""))
        runner.add_git(["switch", "-c"], 0)
        runner.add(lambda cmd: cmd[:1] == ["worker"], 0)
        runner.add(lambda cmd: cmd[:1] == ["verify"], 0)
        c, _ = self.make(runner=runner)
        with self.quiet():
            self.assertEqual(0, c.cmd_run(worker=["worker"], max_iterations=1))
        first = c.state["updates"][0]
        self.assertEqual("LOCAL_TESTS_PASSED", first["status"])
        last_attempt = controller.parse_iso(c.state["last_attempt_at"])
        next_attempt = controller.parse_iso(c.state["next_attempt_at"])
        delta = (next_attempt - last_attempt).total_seconds()
        self.assertGreaterEqual(delta, 20 * 60)
        self.assertLessEqual(delta, 60 * 60)
        self.assertTrue(any(event["event"] == "interval_scheduled"
                            for event in map(json.loads, c.audit_path.read_text(encoding="utf-8").splitlines())))

    def test_required_checks_require_branch_protection_and_admin_enforcement(self):
        config = make_config(publish=True, auto_merge=True)
        runner = FakeRunner().add_git(
            ["remote", "get-url", "origin"], "https://github.com/example/fixture-doctor.git\n")
        c, _ = self.make(config=config, runner=runner)
        def unprotected(cmd):
            return (cmd[:2] == ["gh", "api"]
                    and "branches/main/protection" in " ".join(str(part) for part in cmd))

        unprotected._protection_handler = True
        runner.add(unprotected, (1, "", "Branch not protected"))
        with self.assertRaises(controller.ControllerError) as caught:
            c.fetch_required_checks("gh")
        self.assertIn("branch protection", str(caught.exception).lower())
        self.protect(runner, required=[])
        with self.assertRaises(controller.ControllerError) as caught:
            c.fetch_required_checks("gh", refresh=True)
        self.assertIn("no required status checks", str(caught.exception))
        self.protect(runner, enforce_admins=False)
        with self.assertRaises(controller.ControllerError) as caught:
            c.fetch_required_checks("gh", refresh=True)
        self.assertIn("does not enforce rules for administrators", str(caught.exception))
        self.protect(runner, approvals=1)
        with self.assertRaises(controller.ControllerError) as caught:
            c.fetch_required_checks("gh", refresh=True)
        self.assertIn("requires pull request approvals", str(caught.exception))
        self.protect(runner)
        self.assertEqual(
            ["tests (ubuntu-latest)", "tests (windows-latest)"],
            c.fetch_required_checks("gh", refresh=True),
        )

    def test_strict_ci_monitor_rejects_skipped_and_missing_required_checks(self):
        config = make_config(ci_poll_seconds=5, ci_timeout_seconds=12)
        skipped_runner = FakeRunner().add(
            lambda cmd: cmd[:3] == ["gh", "pr", "checks"],
            controller.CommandResult(0, json.dumps([
                {"name": "tests (windows-latest)", "bucket": "pass", "state": "SUCCESS"},
                {"name": "tests (ubuntu-latest)", "bucket": "skipping", "state": "SKIPPED"},
            ]), ""),
        )
        clock = [0.0]
        c = controller.Controller(
            self.root, config, mini_roadmap(), runner=skipped_runner, now_fn=lambda: NOW,
            monotonic_fn=lambda: clock[0], sleeper=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
        )
        c.required_checks_cache = ["tests (windows-latest)", "tests (ubuntu-latest)"]
        item = self.make_item(c, "AWAITING_REVIEW")
        item.update(pr_number=7, pr_url="https://github.com/example/repo/pull/7")
        with self.quiet():
            self.assertEqual(1, c.monitor_checks(item, "gh"))
        self.assertEqual("FAILED", item["status"])
        self.assertIn("failed or skipped", item["error"])

        missing_runner = FakeRunner().add(
            lambda cmd: cmd[:3] == ["gh", "pr", "checks"],
            controller.CommandResult(0, json.dumps([
                {"name": "tests (windows-latest)", "bucket": "pass", "state": "SUCCESS"},
            ]), ""),
        )
        clock = [0.0]
        c = controller.Controller(
            self.root, config, mini_roadmap(), runner=missing_runner, now_fn=lambda: NOW,
            monotonic_fn=lambda: clock[0], sleeper=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
        )
        c.required_checks_cache = ["tests (windows-latest)", "tests (ubuntu-latest)"]
        item = self.make_item(c, "AWAITING_REVIEW")
        item.update(pr_number=8, pr_url="https://github.com/example/repo/pull/8")
        with self.quiet():
            self.assertEqual(1, c.monitor_checks(item, "gh"))
        self.assertEqual("FAILED", item["status"])
        self.assertIn("missing required checks", item["error"])
        self.assertNotEqual("CI_PASSED", item["status"])

    def test_security_failure_during_publication_stops_scheduler(self):
        token = "ghp_" + "A" * 36
        config = make_config(publish=True, auto_merge=True)
        runner = FakeRunner()
        runner.add_git(["remote", "get-url", "origin"], "https://github.com/example/fixture-doctor.git\n")
        runner.add_git(["rev-parse", "--abbrev-ref", "HEAD"], "update/001-update-1\n")
        runner.add(lambda cmd: cmd[:1] == ["gh"] and cmd[1:2] == ["auth"], 0)
        self.protect(runner)
        runner.add_git(["status", "--porcelain"], "?? secret.txt\n")
        runner.add_git(["add", "--all"], 0)
        runner.add(lambda cmd: git_args(cmd) is not None
                   and git_args(cmd)[:4] == ["-c", "core.whitespace=cr-at-eol", "diff", "--cached"], 0)
        runner.add_git(["diff", "--cached", "--no-ext-diff", "--unified=0"], f"+++ b/secret.txt\n+TOKEN={token}\n")
        runner.add_git(["reset"], 0)
        c, _ = self.make(config=config, runner=runner)
        item = self.make_item(c, "LOCAL_TESTS_PASSED")
        item.update(branch="update/001-update-1", local_verified_at=NOW.isoformat(),
                    local_verification={"passed": True, "checks": []})
        with self.quiet(), mock.patch.object(controller, "resolve_gh", return_value="gh"):
            self.assertEqual(controller.PUBLICATION_FAILED_EXIT,
                             c.cmd_run(worker=["worker"], max_iterations=1))
        self.assertEqual("FAILED", item["status"])
        self.assertIn("credential patterns", item["error"])
        self.assertIsNone(c.state["next_attempt_at"])
        self.assertFalse(any(call["command"][3:4] == ["push"] for call in runner.calls))
        self.assertTrue(any(event["event"] == "loop_stopped"
                            for event in map(json.loads, c.audit_path.read_text(encoding="utf-8").splitlines())))

    def test_campaign_stops_after_configured_verified_releases(self):
        roadmap = mini_roadmap(count=2)
        config = make_config(count=2, publish=True, auto_merge=True)
        c, runner = self.make(config=config, roadmap=roadmap)
        for item in c.state["updates"]:
            item.update(status="POST_RELEASE_VERIFIED", local_verified_at=NOW.isoformat(),
                        pr_url=f"https://github.com/example/fixture-doctor/pull/{item['id']}",
                        commit=f"merge{item['id']}", merged_at=NOW.isoformat(),
                        completed_at=NOW.isoformat(), release_url=f"https://github.com/example/fixture-doctor/releases/tag/v{item['version']}")
        with self.quiet():
            self.assertEqual(0, c.cmd_run(worker=["worker"], max_iterations=5))
        self.assertEqual([], runner.calls)
        self.assertEqual(2, c.verified_release_count())
        self.assertIsNone(c.state["next_attempt_at"])
        events = [event["event"] for event in map(json.loads, c.audit_path.read_text(encoding="utf-8").splitlines())]
        self.assertIn("campaign_complete", events)

    def test_failed_update_is_not_skipped_and_exhausted_budget_stops(self):
        c, runner = self.make()
        first = c.state["updates"][0]
        second = c.state["updates"][1]
        first.update(status="FAILED", attempts=1, error="boom")
        self.assertEqual(1, c.next_work_item()["id"])
        first["attempts"] = c.config.max_attempts_per_update
        with self.quiet():
            self.assertEqual(1, c.cmd_run(worker=["worker"], max_iterations=3))
        self.assertEqual("FAILED", first["status"])
        self.assertEqual("PLANNED", second["status"])
        self.assertEqual(0, second["attempts"])
        self.assertEqual([], runner.calls)

    def test_pending_merged_update_resumes_post_verify(self):
        c, _ = self.make(config=make_config(publish=True, auto_merge=True))
        item = self.make_item(c, "MERGED")
        item.update(commit="merge123", merged_at=NOW.isoformat(),
                    pr_url="https://github.com/example/fixture-doctor/pull/1",
                    branch="update/001-update-1")
        with mock.patch.object(c, "publication_blockers", return_value=[]), \
                mock.patch.object(c, "resolve_gh_required", return_value="gh"), \
                mock.patch.object(c, "post_verify", return_value=0) as post:
            with self.quiet():
                self.assertEqual(0, c.cmd_publish(1))
        post.assert_called_once_with(item, "gh")

    def test_run_lock_prevents_overlap_and_dead_owner_can_recover(self):
        c, _ = self.make()
        other, _ = self.make()
        with c.run_lock():
            with self.assertRaises(controller.ControllerError):
                with self.quiet():
                    other.cmd_run(max_iterations=1, dry_run=True)
            self.assertFalse(other.lock_path.exists())
        self.assertFalse(c.runner_lock_path.exists())
        c.runner_lock_path.write_text(json.dumps({"pid": 999999, "token": "dead"}), encoding="utf-8")
        with self.quiet():
            self.assertEqual(0, other.cmd_run(max_iterations=1, dry_run=True, force=True))
        self.assertFalse(other.runner_lock_path.exists())
        # A lock owner token mismatch must not delete another process's lock.
        with c.lock():
            c.lock_path.write_text(json.dumps({"pid": 123, "token": "someone-else"}), encoding="utf-8")
        self.assertTrue(c.lock_path.exists())
        c.lock_path.unlink()

    def test_verify_release_rejects_missing_assets_and_wrong_commit(self):
        runner = FakeRunner()
        runner.add_git(["remote", "get-url", "origin"], "https://github.com/example/fixture-doctor.git\n")
        runner.add(lambda cmd: cmd[:3] == ["gh", "release", "view"],
                   (0, json.dumps({
                       "tagName": "v0.59.0", "targetCommitish": "main", "name": "Fixture Doctor v0.59.0",
                       "url": "https://github.com/example/fixture-doctor/releases/tag/v0.59.0",
                       "isDraft": False, "isPrerelease": False, "publishedAt": "2026-01-15T10:00:00Z",
                       "assets": [{"name": "SHA256SUMS.txt", "state": "uploaded"}],
                   }), ""))
        c, _ = self.make(runner=runner)
        with self.assertRaises(controller.ControllerError) as caught:
            c.verify_release("v0.59.0", "0.59.0", "merge123", "gh")
        self.assertIn("missing uploaded asset", str(caught.exception))

    def test_invalid_config_types_raise_controller_errors(self):
        path = self.root / "automation" / "config.json"
        base = {"verification": [{"name": "x", "command": ["true"]}]}
        for bad in ({"max_updates": "30"}, {"publish": 1}, {"min_interval_minutes": "20"},
                    {"window_hours": True}, {"timezone": 5}, {"ci_poll_seconds": "5"},
                    {"lock_stale_seconds": 0}, {"worker_command": "python worker.py"}):
            payload = {**base, **bad}
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(controller.ControllerError, msg=str(bad)):
                controller.load_config(path)

    def test_publication_failure_is_not_auto_retried_until_explicit_retry(self):
        config = make_config(publish=True, auto_merge=True)
        runner = FakeRunner()
        c, _ = self.make(config=config, runner=runner)
        item = self.make_item(c, "FAILED")
        item.update(attempts=1, error="security failure", publication_failed_at=NOW.isoformat(),
                    branch="update/001-update-1")
        with self.quiet():
            self.assertEqual(controller.PUBLICATION_FAILED_EXIT,
                             c.cmd_run(worker=["worker"], max_iterations=2, force=True))
        self.assertEqual([], [call for call in runner.calls if call["command"][0] != "git"])
        with self.assertRaises(controller.ControllerError) as caught:
            c.attempt(1, worker=["worker"], force=True)
        self.assertIn("failed publication", str(caught.exception))
        with self.quiet():
            self.assertEqual(0, c.cmd_retry(1))
        self.assertIsNone(item.get("publication_failed_at"))
        self.assertEqual("PLANNED", item["status"])
        # A merged update can only be resumed through post-verify, never retried.
        item.update(status="FAILED", merged_at=NOW.isoformat())
        with self.assertRaises(controller.ControllerError) as caught:
            c.cmd_retry(1)
        self.assertIn("post-verify", str(caught.exception))

    def test_worker_prompt_requires_release_metadata_for_every_update(self):
        from automation import worker
        update = mini_roadmap()["updates"][0]
        prompt = worker.build_prompt(self.root, update, "update/001-update-1", "model/x")
        self.assertIn("Every roadmap update is a release candidate", prompt)
        self.assertIn("check_release.py version", prompt)
        self.assertIn("automation/check_release.py", prompt)
        self.assertIn(update["version"], prompt)

    # ----- CLI ------------------------------------------------------------------------
    def test_cli_dry_run_and_error_exit_codes(self):
        config_data = {
            "schema_version": 1, "timezone": "UTC", "window_start_hour": 0, "window_hours": 24,
            "max_updates": 3,
            "verification": [{"name": "unit", "command": ["{python}", "-c", "pass"]}],
            "blocking_files": [],
        }
        (self.root / "automation" / "roadmap.json").write_text(json.dumps(mini_roadmap()), encoding="utf-8")
        config_path = self.root / "automation" / "test-config.json"
        config_path.write_text(json.dumps(config_data), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = controller.main(["--root", str(self.root), "--config", str(config_path),
                                    "--json", "once", "--dry-run", "--force"])
        self.assertEqual(0, code)
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["dry_run"])
        self.assertFalse(payload["publish_enabled"])
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, controller.main(["--root", str(self.root), "--config",
                                                 str(self.root / "missing.json"), "status"]))
        self.assertFalse((self.root / "automation" / "update-progress.json").exists())


if __name__ == "__main__":
    unittest.main()
