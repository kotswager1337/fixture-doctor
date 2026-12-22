"""Tests for the OpenCode development worker adapter (no live AI calls)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automation import controller
from automation import worker

REPO_ROOT = Path(__file__).resolve().parents[1]


def small_roadmap():
    return {
        "schema_version": 1,
        "project": "fixture-doctor",
        "base_version": "0.58.0",
        "target_version": "0.59.0",
        "total_updates": 1,
        "reevaluate_after_each_update": True,
        "categories": {"A": "Correctness and robustness"},
        "priority_definitions": {"P0": "Critical", "P1": "High", "P2": "Normal"},
        "updates": [{
            "id": 1,
            "version": "0.59.0",
            "category": "A",
            "priority": "P0",
            "title": "Test update",
            "objective": "Test objective",
            "problem": "Test problem",
            "improvement": "Test improvement",
            "files": "src/example.py, tests/test_example.py",
            "dependencies": "Python 3.12+",
            "plan": "Test plan",
            "risk": "Low",
            "tests": "Unit tests",
            "acceptance": "Acceptance criteria",
            "rollback": "Revert the commit.",
        }],
    }


class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "automation").mkdir()
        (self.root / "automation" / "roadmap.json").write_text(
            json.dumps(small_roadmap(), indent=2), encoding="utf-8",
        )
        (self.root / "automation" / "config.json").write_text(json.dumps({
            "schema_version": 1,
            "timezone": "UTC",
            "window_start_hour": 9,
            "window_hours": 12,
            "min_interval_minutes": 20,
            "max_interval_minutes": 60,
            "max_updates": 1,
            "max_attempts_per_update": 3,
            "worker_command": ["{python}", "{root}/automation/worker.py"],
            "worker_timeout_seconds": 120,
            "worker_model": "opencode/deepseek-v4.1-flash-free",
            "worker_cli": None,
            "publish": False,
            "auto_merge": False,
            "base_branch": "main",
            "remote": "origin",
            "github_cli": "gh",
            "verification": [{
                "name": "unit",
                "command": ["{python}", "-c", "pass"],
                "timeout_seconds": 30,
            }],
            "blocking_files": [],
            "license_file": "LICENSE",
            "ci_poll_seconds": 5,
            "ci_timeout_seconds": 30,
            "lock_stale_seconds": 3600,
        }), encoding="utf-8")
        (self.root / "LICENSE").write_text("MIT License\n", encoding="utf-8")
        env_patch = mock.patch.dict(os.environ, {})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        for key in list(os.environ):
            if key.startswith("FIXTURE_DOCTOR_"):
                del os.environ[key]

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = worker.main(list(args))
        return code, json.loads(out.getvalue())

    def test_discover_cli_accepts_existing_file_and_rejects_missing(self):
        fake = self.root / "fake-opencode.exe"
        fake.write_text("placeholder", encoding="utf-8")
        self.assertEqual(str(fake), worker.discover_opencode_cli(str(fake)))

    def test_check_provider_requires_cli_version_and_listed_model(self):
        with mock.patch.object(worker.controller, "run_command", side_effect=[
            controller.CommandResult(0, "opencode v2.6.4\n", ""),
            controller.CommandResult(0, "  opencode/deepseek-v4.1-flash-free\n  other/model\n", ""),
        ]):
            result = worker.check_provider("C:/fake/opencode-cli.exe", "opencode/deepseek-v4.1-flash-free", self.root)
        self.assertTrue(result["available"])
        self.assertEqual("opencode v2.6.4", result["cli_version"])

        with mock.patch.object(worker.controller, "run_command", side_effect=[
            controller.CommandResult(0, "opencode v2.6.4\n", ""),
            controller.CommandResult(0, "  other/model\n", ""),
        ]):
            missing = worker.check_provider("C:/fake/opencode-cli.exe", "opencode/deepseek-v4.1-flash-free", self.root)
        self.assertFalse(missing["available"])
        self.assertIn("not listed", missing["detail"])

        no_cli = worker.check_provider(None, "opencode/deepseek-v4.1-flash-free", self.root)
        self.assertFalse(no_cli["available"])
        self.assertIn("not found", no_cli["detail"])

    def test_provider_failure_detail_only_matches_real_unavailability(self):
        self.assertIsNotNone(worker.provider_failure_detail("Error: 429 Too Many Requests"))
        self.assertIsNotNone(worker.provider_failure_detail("insufficient_quota: usage limit reached"))
        self.assertIsNone(worker.provider_failure_detail("syntax error in generated patch"))

    def test_prompt_contains_update_and_worker_boundaries(self):
        prompt = worker.build_prompt(self.root, small_roadmap()["updates"][0], "update/001-test", "opencode/model")
        self.assertIn("Update ID: 001", prompt)
        self.assertIn("Version: 0.59.0", prompt)
        self.assertIn("Acceptance criteria", prompt)
        self.assertIn("Do not commit", prompt)
        self.assertIn("automation/update-progress.json", prompt)

    def test_dry_run_requires_provider_and_clean_tree_without_writing(self):
        provider = {"available": True, "cli": "C:/fake/opencode-cli.exe",
                    "model": "opencode/deepseek-v4.1-flash-free", "cli_version": "opencode v2.6.4",
                    "detail": "available"}
        clean = {"clean": True, "status_exit": 0, "changed_files": [], "head": "abc", "branch": "update/001-test"}
        with mock.patch.object(worker, "check_provider", return_value=provider), \
                mock.patch.object(worker, "discover_opencode_cli", return_value=provider["cli"]), \
                mock.patch.object(worker, "git_snapshot", return_value=clean):
            code, payload = self.run_main("--root", str(self.root), "--update", "1", "--dry-run")
        self.assertEqual(0, code)
        self.assertEqual("DRY_RUN_READY", payload["status"])
        self.assertEqual([], payload["changed_files"])
        self.assertEqual([], payload["verification"]["checks"])
        self.assertEqual([], list((self.root / "automation").glob("update-progress.json")))
        self.assertEqual([], list((self.root / "automation").glob("runs")))

        dirty = {**clean, "clean": False, "changed_files": ["src/example.py"]}
        with mock.patch.object(worker, "check_provider", return_value=provider), \
                mock.patch.object(worker, "discover_opencode_cli", return_value=provider["cli"]), \
                mock.patch.object(worker, "git_snapshot", return_value=dirty):
            code, payload = self.run_main("--root", str(self.root), "--update", "1", "--dry-run")
        self.assertEqual(1, code)
        self.assertEqual("DRY_RUN_BLOCKED", payload["status"])
        self.assertIn("not clean", payload["error"])

    def test_provider_unavailable_before_ai_exits_75_and_changes_nothing(self):
        provider = {"available": False, "cli": "C:/fake/opencode-cli.exe",
                    "model": "opencode/deepseek-v4.1-flash-free", "cli_version": "opencode v2.6.4",
                    "detail": "Configured model is not listed by the OpenCode CLI."}
        clean = {"clean": True, "status_exit": 0, "changed_files": [], "head": "abc", "branch": "update/001-test"}
        with mock.patch.object(worker, "check_provider", return_value=provider), \
                mock.patch.object(worker, "discover_opencode_cli", return_value=provider["cli"]), \
                mock.patch.object(worker, "git_snapshot", return_value=clean), \
                mock.patch.object(worker.controller, "run_command") as run:
            code, payload = self.run_main("--root", str(self.root), "--update", "1")
        self.assertEqual(75, code)
        self.assertEqual("PROVIDER_UNAVAILABLE", payload["status"])
        self.assertTrue(payload["provider_unavailable"])
        run.assert_not_called()

    def _run_real_path(self, run_results, snapshots):
        provider = {"available": True, "cli": "C:/fake/opencode-cli.exe",
                    "model": "opencode/deepseek-v4.1-flash-free", "cli_version": "opencode v2.6.4",
                    "detail": "available"}
        with mock.patch.object(worker, "check_provider", return_value=provider), \
                mock.patch.object(worker, "discover_opencode_cli", return_value=provider["cli"]), \
                mock.patch.object(worker, "git_snapshot", side_effect=snapshots), \
                mock.patch.object(worker.controller, "run_command", side_effect=run_results):
            return self.run_main("--root", str(self.root), "--update", "1", "--branch", "update/001-test")

    def test_successful_worker_run_returns_structured_verification_and_changes(self):
        before = {"clean": True, "status_exit": 0, "changed_files": [], "head": "abc", "branch": "update/001-test"}
        after = {**before, "clean": False, "changed_files": ["src/example.py", "tests/test_example.py"]}
        code, payload = self._run_real_path(
            [controller.CommandResult(0, '{"ok": true}', ""), controller.CommandResult(0, "ok", "")],
            [before, after, after],
        )
        self.assertEqual(0, code)
        self.assertEqual("IMPLEMENTED_LOCAL_VERIFICATION_PASSED", payload["status"])
        self.assertTrue(payload["verification"]["passed"])
        self.assertEqual("PASS", payload["verification"]["checks"][0]["status"])
        self.assertEqual(["src/example.py", "tests/test_example.py"], payload["changed_files"])

    def test_worker_verification_failure_and_empty_diff_are_not_success(self):
        before = {"clean": True, "status_exit": 0, "changed_files": [], "head": "abc", "branch": "update/001-test"}
        after = {**before, "clean": False, "changed_files": ["src/example.py"]}
        code, payload = self._run_real_path(
            [controller.CommandResult(0, '{"ok": true}', ""), controller.CommandResult(3, "", "failed")],
            [before, after, after],
        )
        self.assertEqual(1, code)
        self.assertEqual("LOCAL_VERIFICATION_FAILED", payload["status"])
        self.assertFalse(payload["verification"]["passed"])
        self.assertEqual("FAIL", payload["verification"]["checks"][0]["status"])

        code, payload = self._run_real_path([controller.CommandResult(0, '{"ok": true}', "")], [before, before])
        self.assertEqual(1, code)
        self.assertEqual("NO_SOURCE_CHANGES", payload["status"])
        self.assertFalse(payload["verification"]["passed"] is True)

    def test_controller_state_progress_is_exempt_only_for_controller_launches(self):
        root = self.root

        def git(*args):
            result = controller.run_command(["git", "-C", str(root), *args], root, 60, None)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)

        progress = root / "automation" / "update-progress.json"
        history = root / "automation" / "UPDATE_HISTORY.md"
        progress.write_text('{"updates": []}\n', encoding="utf-8", newline="\n")
        history.write_text("# history\n", encoding="utf-8", newline="\n")
        git("init", "-q")
        git("config", "user.email", "test@example.com")
        git("config", "user.name", "Test")
        git("config", "core.autocrlf", "false")
        git("add", "-A")
        git("commit", "-q", "-m", "base")

        progress.write_text('{"updates": [], "attempt": 1}\n', encoding="utf-8", newline="\n")
        history.write_text("# history\n\nattempt\n", encoding="utf-8", newline="\n")
        dirty = worker.git_snapshot(root)
        self.assertFalse(dirty["clean"])
        self.assertEqual(
            {"automation/update-progress.json", "automation/UPDATE_HISTORY.md"},
            set(dirty["changed_files"]),
        )
        self.assertEqual(frozenset(), worker.controller_state_exemptions())
        before = worker.file_fingerprints(root, frozenset(worker.CONTROLLER_STATE_PATHS))

        with mock.patch.dict(worker.os.environ, {
            "FIXTURE_DOCTOR_RUN_ID": "20260115T090000Z-1",
            "FIXTURE_DOCTOR_UPDATE_ID": "001",
        }, clear=False):
            exemptions = worker.controller_state_exemptions()
            managed = worker.git_snapshot(root, exemptions)
        self.assertEqual(frozenset(worker.CONTROLLER_STATE_PATHS), exemptions)
        self.assertTrue(managed["clean"])
        self.assertEqual([], managed["changed_files"])
        self.assertEqual(
            {"automation/update-progress.json", "automation/UPDATE_HISTORY.md"},
            set(managed["controller_state_changes"]),
        )

        (root / "src").mkdir(exist_ok=True)
        (root / "src" / "new.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
        with mock.patch.dict(worker.os.environ, {
            "FIXTURE_DOCTOR_RUN_ID": "20260115T090000Z-1",
            "FIXTURE_DOCTOR_UPDATE_ID": "001",
        }, clear=False):
            blocked = worker.git_snapshot(root, worker.controller_state_exemptions())
        self.assertFalse(blocked["clean"])
        self.assertEqual(1, len(blocked["changed_files"]))
        self.assertTrue(blocked["changed_files"][0].startswith("src"))

        history.write_text("# history\n\nattempt changed\n", encoding="utf-8", newline="\n")
        after = worker.file_fingerprints(root, frozenset(worker.CONTROLLER_STATE_PATHS))
        self.assertNotEqual(before, after)

    def test_worker_rejects_ai_edits_to_controller_state(self):
        provider = {"available": True, "cli": "C:/fake/opencode-cli.exe",
                    "model": "opencode/deepseek-v4.1-flash-free", "cli_version": "opencode v2.6.4",
                    "detail": "available"}
        before = {"clean": True, "status_exit": 0, "changed_files": [], "head": "abc", "branch": "update/001-test"}
        after = {**before, "clean": False, "changed_files": ["src/example.py"]}
        with mock.patch.object(worker, "check_provider", return_value=provider), \
                mock.patch.object(worker, "discover_opencode_cli", return_value=provider["cli"]), \
                mock.patch.object(worker, "controller_state_exemptions",
                                  return_value=frozenset({"automation/update-progress.json"})), \
                mock.patch.object(worker, "file_fingerprints",
                                  side_effect=[{"automation/update-progress.json": "before"},
                                               {"automation/update-progress.json": "after"}]), \
                mock.patch.object(worker, "git_snapshot", side_effect=[before, after]), \
                mock.patch.object(worker.controller, "run_command",
                                  return_value=controller.CommandResult(0, '{"ok": true}', "")) as run:
            code, payload = self.run_main("--root", str(self.root), "--update", "1", "--branch", "update/001-test")
        self.assertEqual(1, code)
        self.assertEqual("CONTROLLER_STATE_MODIFIED", payload["status"])
        self.assertIn("controller-managed", payload["error"])
        self.assertEqual(1, run.call_count)

    def test_local_verification_scrubs_controller_launch_environment(self):
        seen = []

        def fake_run(command, cwd, timeout, env, *, unset_env=()):
            seen.append(unset_env)
            return controller.CommandResult(0, "ok", "")

        config = controller.load_config(self.root / "automation" / "config.json")
        with mock.patch.object(worker.controller, "run_command", side_effect=fake_run):
            passed, checks = worker.run_local_verification(self.root, config, "run-1")
        self.assertTrue(passed)
        self.assertEqual(["PASS"], [check["status"] for check in checks])
        self.assertEqual(1, len(seen))
        self.assertIn("FIXTURE_DOCTOR_UPDATE_ID", seen[0])
        self.assertIn("FIXTURE_DOCTOR_RUN_ID", seen[0])

    def test_local_verification_expands_update_version_tokens(self):
        config = controller.load_config(self.root / "automation" / "config.json")
        config.verification = [{
            "name": "versioned",
            "command": ["{python}", "-c", "pass", "{version}", "{id}"],
            "env": {"FIXTURE_DOCTOR_EXPECTED_VERSION": "{version}"},
            "timeout_seconds": 30,
        }]
        seen = []

        def fake_run(command, cwd, timeout, env, *, unset_env=()):
            seen.append((command, env))
            return controller.CommandResult(0, "ok", "")

        update = {"id": 1, "version": "0.59.0", "title": "Test update"}
        with mock.patch.object(worker.controller, "run_command", side_effect=fake_run):
            passed, checks = worker.run_local_verification(self.root, config, "run-1", update)
        self.assertTrue(passed)
        self.assertEqual(["PASS"], [check["status"] for check in checks])
        self.assertEqual("0.59.0", checks[0]["command"][-2])
        self.assertEqual("001", checks[0]["command"][-1])
        self.assertEqual({"FIXTURE_DOCTOR_EXPECTED_VERSION": "0.59.0"}, seen[0][1])
        self.assertNotIn("{version}", " ".join(checks[0]["command"]))

    def test_ai_invocation_keeps_controller_launch_environment_while_verification_scrubs_it(self):
        provider = {"available": True, "cli": "C:/fake/opencode-cli.exe",
                    "model": "opencode/deepseek-v4.1-flash-free", "cli_version": "opencode v2.6.4",
                    "detail": "available"}
        before = {"clean": True, "status_exit": 0, "changed_files": [], "head": "abc", "branch": "update/001-test"}
        after = {**before, "clean": False, "changed_files": ["src/example.py"]}
        seen = []

        def fake_run(command, cwd, timeout, env=None, *, unset_env=()):
            seen.append((command[:1], env, unset_env))
            if len(seen) == 1:
                return controller.CommandResult(0, '{"ok": true}', "")
            return controller.CommandResult(0, "ok", "")

        with mock.patch.object(worker, "check_provider", return_value=provider), \
                mock.patch.object(worker, "discover_opencode_cli", return_value=provider["cli"]), \
                mock.patch.object(worker, "git_snapshot", side_effect=[before, after, after]), \
                mock.patch.object(worker.controller, "run_command", side_effect=fake_run):
            code, payload = self.run_main("--root", str(self.root), "--update", "1", "--branch", "update/001-test")
        self.assertEqual(0, code, payload)
        self.assertEqual("IMPLEMENTED_LOCAL_VERIFICATION_PASSED", payload["status"])
        self.assertEqual(2, len(seen))
        self.assertEqual(["C:/fake/opencode-cli.exe"], seen[0][0])
        self.assertEqual((), seen[0][2])
        self.assertIn("FIXTURE_DOCTOR_UPDATE_ID", seen[1][2])
        self.assertIn("FIXTURE_DOCTOR_RUN_ID", seen[1][2])

    def test_worker_usage_limit_after_partial_changes_reports_75(self):
        before = {"clean": True, "status_exit": 0, "changed_files": [], "head": "abc", "branch": "update/001-test"}
        after = {**before, "clean": False, "changed_files": ["src/example.py"]}
        code, payload = self._run_real_path(
            [controller.CommandResult(1, "", "429 too many requests")],
            [before, after],
        )
        self.assertEqual(75, code)
        self.assertEqual("PROVIDER_UNAVAILABLE", payload["status"])
        self.assertTrue(payload["provider_unavailable"])
        self.assertIn("429", payload["error"])


if __name__ == "__main__":
    unittest.main()
