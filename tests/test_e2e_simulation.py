"""Isolated local end-to-end dry-run simulation for Fixture Doctor automation.

The simulation uses a temporary Git repository, a scripted fake OpenCode CLI and
the real controller, worker adapter and local verification commands. It never
pushes, opens a pull request, merges, releases, or touches the real repository.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MODEL = "opencode/deepseek-v4.1-flash-free"

FAKE_OPENCODE = '''"""Scripted OpenCode CLI used only by the local automation simulation."""
import json
import os
import sys
from pathlib import Path

MODEL = "opencode/deepseek-v4.1-flash-free"
argument = sys.argv[1] if len(sys.argv) > 1 else ""
if argument == "--version":
    print("opencode v0.0-simulation")
    raise SystemExit(0)
if argument == "models":
    print(MODEL)
    raise SystemExit(0)
if argument != "run":
    print("unsupported fake opencode command: " + argument, file=sys.stderr)
    raise SystemExit(2)

mode = os.environ.get("FAKE_OPENCODE_MODE", "normal")
if mode == "unavailable":
    print("429 Too Many Requests: simulated usage limit", file=sys.stderr)
    raise SystemExit(1)

update_id = os.environ["FIXTURE_DOCTOR_UPDATE_ID"]
version = os.environ["FIXTURE_DOCTOR_VERSION"]
title = os.environ["FIXTURE_DOCTOR_TITLE"]
root = Path.cwd()

if mode == "fail_verification":
    test_file = root / "tests" / "test_simulated_failure.py"
    test_file.write_text(
        "import unittest\\n\\n"
        "class SimulatedFailure(unittest.TestCase):\\n"
        "    def test_expected_failure(self):\\n"
        "        self.fail('simulated regression')\\n",
        encoding="utf-8",
        newline="\\n",
    )
    print(json.dumps({"simulated": "failing verification"}))
    raise SystemExit(0)

if mode == "normal":
    source = root / "src" / ("update_" + update_id + ".py")
    source.write_text(
        "VERSION = " + repr(version) + "\\nTITLE = " + repr(title) + "\\n",
        encoding="utf-8",
        newline="\\n",
    )
    test_file = root / "tests" / ("test_update_" + update_id + ".py")
    test_file.write_text(
        "import unittest\\n\\n"
        "from update_" + update_id + " import TITLE, VERSION\\n\\n"
        "class Update" + update_id + "Test(unittest.TestCase):\\n"
        "    def test_metadata(self):\\n"
        "        self.assertEqual(" + repr(version) + ", VERSION)\\n"
        "        self.assertEqual(" + repr(title) + ", TITLE)\\n",
        encoding="utf-8",
        newline="\\n",
    )
    print(json.dumps({"simulated": "implemented", "update": update_id, "version": version}))
    raise SystemExit(0)

print("unknown FAKE_OPENCODE_MODE: " + mode, file=sys.stderr)
raise SystemExit(2)
'''


def mini_roadmap(count=4):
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
            "files": f"src/update_{number:03d}.py, tests/test_update_{number:03d}.py",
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


def decode_json_stream(text):
    decoder = json.JSONDecoder()
    values = []
    index = 0
    while True:
        while index < len(text) and text[index].isspace():
            index += 1
        if index >= len(text):
            break
        value, index = decoder.raw_decode(text, index)
        values.append(value)
    return values


class EndToEndSimulationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.repo = base / "repo"
        self.tools = base / "tools"
        self.repo.mkdir()
        self.tools.mkdir()
        automation = self.repo / "automation"
        automation.mkdir()
        for name in ("controller.py", "worker.py"):
            shutil.copy2(REPO_ROOT / "automation" / name, automation / name)
        (self.repo / "src").mkdir()
        (self.repo / "tests").mkdir()
        (self.repo / ".gitignore").write_text(
            "__pycache__/\n*.pyc\nautomation/runs/\nautomation/audit.log\n"
            "automation/.controller.lock\nautomation/.runner.lock\nautomation/STOP\nautomation/*.tmp\n"
            "automation/update-progress.json\nautomation/UPDATE_HISTORY.md\n",
            encoding="utf-8", newline="\n",
        )
        (self.repo / "LICENSE").write_text(
            "MIT License\n\nCopyright (c) 2026 kotswager1337\n", encoding="utf-8", newline="\n",
        )
        (self.repo / "PUBLICATION-STATUS.md").write_text(
            "# Project license\n\nProject code is distributed under the MIT license.\n",
            encoding="utf-8", newline="\n",
        )
        (self.repo / "src" / "baseline.py").write_text(
            "def baseline_ok():\n    return True\n", encoding="utf-8", newline="\n",
        )
        (self.repo / "tests" / "test_baseline.py").write_text(
            "import unittest\n\nfrom baseline import baseline_ok\n\n"
            "class BaselineTest(unittest.TestCase):\n"
            "    def test_baseline(self):\n        self.assertTrue(baseline_ok())\n",
            encoding="utf-8", newline="\n",
        )
        (automation / "roadmap.json").write_text(
            json.dumps(mini_roadmap(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
        self.fake_cli = self.tools / "fake_opencode.py"
        self.fake_cli.write_text(FAKE_OPENCODE, encoding="utf-8", newline="\n")
        self.config_path = automation / "config.json"
        self.config_data = {
            "schema_version": 1,
            "timezone": "UTC",
            "window_start_hour": 0,
            "window_hours": 24,
            "min_interval_minutes": 20,
            "max_interval_minutes": 60,
            "max_updates": 4,
            "max_attempts_per_update": 3,
            "worker_command": ["{python}", "{root}/automation/worker.py"],
            "worker_timeout_seconds": 120,
            "worker_model": MODEL,
            "worker_cli": str(self.fake_cli),
            "publish": False,
            "auto_merge": False,
            "base_branch": "main",
            "remote": "origin",
            "github_cli": "fixture-doctor-missing-gh",
            "verification": [
                {
                    "name": "compile",
                    "command": ["{python}", "-m", "compileall", "-q", "src", "automation", "tests"],
                    "timeout_seconds": 60,
                },
                {
                    "name": "unittest",
                    "command": ["{python}", "-m", "unittest", "discover", "-s", "tests", "-v"],
                    "env": {"PYTHONPATH": "{src}"},
                    "timeout_seconds": 120,
                },
            ],
            "blocking_files": ["PUBLICATION-STATUS.md"],
            "license_file": "LICENSE",
            "ci_poll_seconds": 1,
            "ci_timeout_seconds": 5,
            "lock_stale_seconds": 3600,
        }
        self.config_path.write_text(
            json.dumps(self.config_data, indent=2) + "\n", encoding="utf-8", newline="\n",
        )
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Fixture Doctor Simulation")
        self.git("config", "user.email", "simulation@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        self.git("add", "--all")
        self.git("commit", "-m", "Simulation baseline")
        self.remote = base / "origin.git"
        subprocess.run(["git", "init", "--bare", str(self.remote)], check=True,
                       capture_output=True, text=True)
        self.git("remote", "add", "origin", str(self.remote))
        self.git("push", "-u", "origin", "main")

    def git(self, *args, check=True):
        result = subprocess.run(
            ["git", "-C", str(self.repo), *args], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60,
        )
        if check and result.returncode:
            self.fail(f"git {' '.join(args)} failed: {result.stdout}\n{result.stderr}")
        return result

    def controller(self, *args, mode="normal", config=None):
        command = [
            sys.executable, str(self.repo / "automation" / "controller.py"),
            "--root", str(self.repo),
        ]
        if config is not None:
            command += ["--config", str(config)]
        command += ["--json", *args]
        environment = {
            **os.environ,
            "FAKE_OPENCODE_MODE": mode,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        return subprocess.run(
            command, cwd=self.repo, env=environment, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=180,
        )

    def payloads(self, result):
        try:
            return decode_json_stream(result.stdout)
        except ValueError as error:
            self.fail(f"Invalid JSON output ({error}):\n{result.stdout}\n{result.stderr}")

    def state(self):
        return json.loads((self.repo / "automation" / "update-progress.json").read_text(encoding="utf-8"))

    def save_state(self, state):
        (self.repo / "automation" / "update-progress.json").write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n",
        )

    def item(self, state, update_id):
        return next(entry for entry in state["updates"] if entry["id"] == update_id)

    def run_dirs(self):
        runs = self.repo / "automation" / "runs"
        return sorted(path.name for path in runs.glob("*")) if runs.is_dir() else []

    def latest_result(self, run_id):
        return json.loads(
            (self.repo / "automation" / "runs" / run_id / "worker-result.json").read_text(encoding="utf-8")
        )

    def test_full_local_dry_run_simulation(self):
        initial_head = self.git("rev-parse", "HEAD").stdout.strip()
        initialized = self.controller("init")
        self.assertEqual(0, initialized.returncode, initialized.stdout + initialized.stderr)
        state = self.state()
        self.assertEqual([1, 2, 3, 4], [entry["id"] for entry in state["updates"]])
        self.assertEqual(["PLANNED"] * 4, [entry["status"] for entry in state["updates"]])

        # Dry-run preview must not call the worker, create runs or mutate progress.
        preview = self.controller("run", "--dry-run")
        self.assertEqual(0, preview.returncode, preview.stdout + preview.stderr)
        preview_payload = self.payloads(preview)[-1]
        self.assertTrue(preview_payload["dry_run"])
        self.assertEqual(1, preview_payload["update"]["id"])
        self.assertEqual("PLANNED", preview_payload["update"]["status"])
        self.assertEqual([], self.run_dirs())
        self.assertEqual([], [entry["attempts"] for entry in self.state()["updates"] if entry["attempts"]])

        # 1. Scheduler run invokes the real worker adapter, selects update 001,
        # creates its branch, applies scripted changes and verifies twice.
        first = self.controller("run", "--max-iterations", "1", "--force", "--no-publish", mode="normal")
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        state = self.state()
        first_item = self.item(state, 1)
        self.assertEqual("LOCAL_TESTS_PASSED", first_item["status"])
        self.assertEqual(1, first_item["attempts"])
        self.assertEqual("update/001-update-1", first_item["branch"])
        self.assertIsNotNone(first_item["local_verified_at"])
        self.assertTrue(first_item["local_verification"]["passed"])
        self.assertEqual(2, len(first_item["local_verification"]["checks"]))
        self.assertEqual("update/001-update-1", self.git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip())
        self.assertTrue((self.repo / "src" / "update_001.py").is_file())
        self.assertTrue((self.repo / "tests" / "test_update_001.py").is_file())
        # The worker/controller never commit; publication alone would create the commit.
        self.assertEqual(initial_head, self.git("rev-parse", "HEAD").stdout.strip())
        self.assertEqual("0", self.git("rev-list", "--count", "main..HEAD").stdout.strip())
        self.assertIsNone(first_item["commit"])
        run_dirs = self.run_dirs()
        self.assertEqual(1, len(run_dirs))
        worker_result = self.latest_result(run_dirs[0])
        self.assertEqual("IMPLEMENTED_LOCAL_VERIFICATION_PASSED", worker_result["status"])
        self.assertTrue(worker_result["verification"]["passed"])
        self.assertIn("src/update_001.py", worker_result["changed_files"])
        self.assertIn("tests/test_update_001.py", worker_result["changed_files"])
        self.assertEqual(1, worker_result["update"]["id"])
        opencode_log = (self.repo / "automation" / "runs" / run_dirs[0] / "opencode.log").read_text(encoding="utf-8")
        self.assertIn("--model opencode/deepseek-v4.1-flash-free", opencode_log)
        self.assertIn("--format json", opencode_log)
        self.assertIn("--auto", opencode_log)
        last_attempt = datetime.fromisoformat(state["last_attempt_at"].replace("Z", "+00:00"))
        next_attempt = datetime.fromisoformat(state["next_attempt_at"].replace("Z", "+00:00"))
        delay = (next_attempt - last_attempt).total_seconds()
        self.assertGreaterEqual(delay, 20 * 60)
        self.assertLessEqual(delay, 60 * 60)
        audit = self.controller("audit")
        self.assertEqual(0, audit.returncode, audit.stdout + audit.stderr)

        # 2. Persistence/restart: a new process reloads state and waits for the
        # scheduled interval during dry-run instead of starting another attempt.
        waiting = self.controller("run", "--dry-run")
        self.assertEqual(0, waiting.returncode, waiting.stdout + waiting.stderr)
        waiting_payload = self.payloads(waiting)[-1]
        self.assertIn("waiting_until", waiting_payload)
        self.assertEqual(run_dirs, self.run_dirs())
        reloaded = self.state()
        self.assertEqual(1, self.item(reloaded, 1)["attempts"])
        self.assertEqual("LOCAL_TESTS_PASSED", self.item(reloaded, 1)["status"])
        # Publication is disabled, so local acceptance did not commit. Clean the
        # sandbox worktree before simulating the next update attempt.
        self.git("reset", "--hard", "HEAD")
        self.git("clean", "-fd")
        self.assertEqual("", self.git("status", "--porcelain").stdout.strip())

        # 3. Verification failure must be detected and recorded as FAILED.
        failed = self.controller("once", "--update", "2", "--force", "--no-publish", mode="fail_verification")
        self.assertEqual(1, failed.returncode, failed.stdout + failed.stderr)
        failed_state = self.state()
        failed_item = self.item(failed_state, 2)
        self.assertEqual("FAILED", failed_item["status"])
        self.assertEqual(1, failed_item["attempts"])
        self.assertIn("code 1", failed_item["error"])
        self.assertIsNone(failed_item["local_verified_at"])
        self.assertEqual("update/002-update-2", self.git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip())
        failed_runs = self.run_dirs()
        self.assertEqual(2, len(failed_runs))
        failed_result = self.latest_result(failed_runs[-1])
        self.assertEqual("LOCAL_VERIFICATION_FAILED", failed_result["status"])
        self.assertFalse(failed_result["verification"]["passed"])
        self.assertEqual("FAIL", next(
            check["status"] for check in failed_result["verification"]["checks"] if check["name"] == "unittest"
        ))
        self.assertEqual(0, self.controller("audit").returncode)
        # Clean the sandbox worktree before the next branch attempt.
        self.git("reset", "--hard", "HEAD")
        self.git("clean", "-fd")
        self.assertEqual("", self.git("status", "--porcelain").stdout.strip())

        # 4. Provider unavailability pauses safely without consuming an attempt,
        # then a later run resumes only after clean state and provider recovery.
        paused = self.controller("once", "--update", "3", "--force", "--no-publish", mode="unavailable")
        self.assertEqual(6, paused.returncode, paused.stdout + paused.stderr)
        paused_state = self.state()
        paused_item = self.item(paused_state, 3)
        self.assertEqual("PLANNED", paused_item["status"])
        self.assertEqual(0, paused_item["attempts"])
        self.assertEqual(1, paused_item["provider_pauses"])
        self.assertTrue(paused_state["provider_paused"])
        self.assertIn("429", paused_state["provider_pause_reason"])
        self.assertIsNotNone(paused_state["next_attempt_at"])
        paused_run = self.run_dirs()[-1]
        self.assertEqual("PROVIDER_UNAVAILABLE", self.latest_result(paused_run)["status"])
        self.assertEqual("", self.git("status", "--porcelain").stdout.strip())
        status = self.controller("status")
        self.assertEqual(0, status.returncode)
        self.assertTrue(self.payloads(status)[-1]["provider_paused"])
        self.assertEqual(0, self.controller("audit").returncode)

        resumed = self.controller("once", "--update", "3", "--force", "--no-publish", mode="normal")
        self.assertEqual(0, resumed.returncode, resumed.stdout + resumed.stderr)
        resumed_state = self.state()
        resumed_item = self.item(resumed_state, 3)
        self.assertEqual("LOCAL_TESTS_PASSED", resumed_item["status"])
        self.assertEqual(1, resumed_item["attempts"])
        self.assertEqual(1, resumed_item["provider_pauses"])
        self.assertFalse(resumed_state["provider_paused"])
        self.assertIsNone(resumed_state["provider_pause_reason"])
        self.assertIsNone(resumed_state["provider_paused_at"])
        self.assertEqual("update/003-update-3", self.git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip())
        self.assertTrue((self.repo / "src" / "update_003.py").is_file())
        self.assertTrue((self.repo / "tests" / "test_update_003.py").is_file())
        self.assertEqual(0, self.controller("audit").returncode)
        self.git("reset", "--hard", "HEAD")
        self.git("clean", "-fd")
        self.assertEqual("", self.git("status", "--porcelain").stdout.strip())

        # 5. Recovery marks a simulated interrupted attempt FAILED, never passed.
        interrupted = self.state()
        interrupted_item = self.item(interrupted, 4)
        interrupted_item.update(
            status="IN_PROGRESS", attempts=1, error=None,
            started_at="2026-01-15T09:00:00Z", branch="update/004-update-4",
        )
        self.save_state(interrupted)
        recovered = self.controller("recover")
        self.assertEqual(0, recovered.returncode, recovered.stdout + recovered.stderr)
        self.assertEqual([4], self.payloads(recovered)[-1]["recovered"])
        recovered_state = self.state()
        recovered_item = self.item(recovered_state, 4)
        self.assertEqual("FAILED", recovered_item["status"])
        self.assertIn("Recovered", recovered_item["error"])
        self.assertEqual(1, recovered_item["attempts"])
        self.assertIsNone(recovered_item["local_verified_at"])
        self.assertEqual(0, self.controller("audit").returncode)

        # 6. Publication blocking: disabled publication and configured blockers
        # stop before commit, push, PR creation, CI or merge.
        blocked_disabled = self.controller("publish", "--update", "1")
        self.assertEqual(5, blocked_disabled.returncode, blocked_disabled.stdout + blocked_disabled.stderr)
        disabled_payload = self.payloads(blocked_disabled)[-1]
        self.assertTrue(any("publish=false" in blocker for blocker in disabled_payload["blocked"]))
        self.assertEqual("LOCAL_TESTS_PASSED", self.item(self.state(), 1)["status"])

        self.git("remote", "remove", "origin")
        open_config = self.tools / "open-config.json"
        config_data = json.loads(self.config_path.read_text(encoding="utf-8"))
        config_data["publish"] = True
        open_config.write_text(json.dumps(config_data, indent=2) + "\n", encoding="utf-8", newline="\n")
        blocked_open = self.controller("publish", "--update", "3", config=open_config)
        self.assertEqual(5, blocked_open.returncode, blocked_open.stdout + blocked_open.stderr)
        blockers = "\n".join(self.payloads(blocked_open)[-1]["blocked"])
        self.assertIn("PUBLICATION-STATUS.md", blockers)
        self.assertIn("origin", blockers)
        self.assertEqual("LOCAL_TESTS_PASSED", self.item(self.state(), 3)["status"])
        self.assertIsNone(self.item(self.state(), 3)["commit"])
        self.assertEqual("", self.git("remote").stdout.strip())
        self.assertEqual("0", self.git("rev-list", "--count", "main..HEAD").stdout.strip())
        self.assertEqual("update/003-update-3", self.git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip())
        self.assertEqual("", self.git("status", "--porcelain").stdout.strip())
        self.assertEqual(initial_head, self.git("rev-parse", "main").stdout.strip())
        self.assertEqual(0, self.controller("audit").returncode)


if __name__ == "__main__":
    unittest.main()
