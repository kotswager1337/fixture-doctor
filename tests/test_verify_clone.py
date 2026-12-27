import argparse
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fixture_doctor import clone
from fixture_doctor.cli import main

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from clone_demo import create_demo, git


@unittest.skipUnless(shutil.which("git"), "Git is required")
class CloneTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.remote = self.directory / "remote"
        self.remote.mkdir()
        self.parser = argparse.ArgumentParser()
        clone.add_command(self.parser.add_subparsers())

    def args(self, *options):
        return self.parser.parse_args(["verify-clone", self.remote.as_uri(), *options])

    def verify(self, *options):
        return clone.verify(self.args(*options), local_remote=self.remote)

    def test_release_71_reports_fresh_clone_scope_before_resource_failure(self):
        missing, _ = create_demo(self.remote)
        result = self.verify("--ref", "missing")
        self.assertEqual(result["commit"], missing)
        self.assertEqual(result["stages"]["submodules"]["verified"], [])
        self.assertEqual(result["stages"]["git_lfs"]["repositories"], [{"path": ".", "pointers": 0, "verified": 0}])
        self.assertFalse(result["stages"]["engine"]["executed"])
        self.assertEqual(result["failed_stage"], "resources")
        self.assertTrue((self.remote / "assets/player.svg").is_file())

    def test_ignored_author_asset_and_annotated_tag(self):
        missing, _ = create_demo(self.remote)
        self.assertTrue((self.remote / "assets/player.svg").is_file())
        report_path = self.directory / "report.json"
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = clone.run_cli(self.args("--ref", "missing", "--report", str(report_path)),
                                 local_remote=self.remote)
        self.assertEqual(code, 1)
        self.assertIn("MISSING_RESOURCE main.tscn:3 res://assets/player.svg", output.getvalue())
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["commit"], missing)
        self.assertEqual(report["stages"]["resources"]["status"], "FAIL")
        self.assertEqual(report["stages"]["import"]["status"], "SKIPPED")
        self.assertEqual(report["stages"]["startup"]["status"], "SKIPPED")

    def test_case_mismatch_in_subdirectory_and_branch(self):
        create_demo(self.remote, "examples/platformer")
        scene = self.remote / "examples/platformer/main.tscn"
        scene.write_text(scene.read_text().replace("player.svg", "Player.svg"), encoding="utf-8")
        git(self.remote, "commit", "-am", "Change reference case")
        report = self.verify("--ref", "main", "--project-dir", "examples/platformer")
        self.assertEqual(report["exit_code"], 1, report)
        self.assertIn("CASE_MISMATCH", [finding["code"] for finding in report["stages"]["resources"]["findings"]])

    def test_static_default_and_opt_in_engine_failure(self):
        _, complete = create_demo(self.remote)
        with patch.object(clone, "engine_version") as engine:
            result = self.verify("--ref", complete)
        engine.assert_not_called()
        self.assertEqual((result["mode"], result["exit_code"]), ("static", 0), result)
        self.assertTrue(result["stages"]["resources"]["executed"])
        self.assertFalse(result["stages"]["engine"]["executed"])
        result = self.verify("--ref", complete, "--godot", "no-fixture-doctor-test-engine")
        self.assertEqual((result["mode"], result["exit_code"], result["failed_stage"]), ("godot", 2, "engine"))
        self.assertTrue(result["stages"]["engine"]["executed"])
        self.assertFalse(result["stages"]["import"]["executed"])

    def test_compare_local_classifies_ignored_untracked_and_index_only(self):
        missing, _ = create_demo(self.remote)
        git(self.remote, "switch", "--detach", missing)
        scene = self.remote / "main.tscn"
        with scene.open("a", encoding="utf-8") as file:
            file.write('\n[ext_resource path="res://local.svg"]\n[ext_resource path="res://staged.svg"]\n')
        (self.remote / "local.svg").touch()
        (self.remote / "staged.svg").touch()
        git(self.remote, "add", "staged.svg")
        git(self.remote, "restore", "--source", "main", "--worktree", "--", "assets/player.svg")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = main(["compare-local", str(self.remote), "--format", "json"])
        self.assertEqual(code, 1)
        result = json.loads(output.getvalue())
        findings = {item["path"]: item for item in result["findings"]}
        self.assertEqual(result["commit"], missing)
        self.assertEqual(findings["assets/player.svg"]["status"], "ignored")
        self.assertEqual(findings["assets/player.svg"]["ignore_rule"]["file"], ".gitignore")
        self.assertEqual(findings["local.svg"]["status"], "untracked")
        self.assertEqual(findings["staged.svg"]["status"], "index_only")

    def test_invalid_ref(self):
        create_demo(self.remote)
        report = self.verify("--ref", "no-such-ref")
        self.assertEqual(report["exit_code"], 2, report)
        self.assertEqual(report["stages"]["clone"]["status"], "ERROR")
        self.assertEqual(report["stages"]["submodules"]["status"], "SKIPPED")

    def test_reject_outside_project_and_non_github_remote(self):
        report = self.verify("--project-dir", "../outside")
        self.assertEqual(report["exit_code"], 2)
        for url in ("file:///tmp/project", "http://github.com/o/r", "https://github.com.evil.test/o/r",
                    "https://user@github.com/o/r", "https://github.com/o/r?foo=bar"):
            with self.subTest(url=url), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["verify-clone", url]), 2)

    def test_broken_submodule(self):
        create_demo(self.remote)
        dependency = self.directory / "dependency"
        dependency.mkdir()
        git(dependency, "init", "-b", "main")
        git(dependency, "commit", "--allow-empty", "-m", "Dependency revision")
        git(self.remote, "-c", "protocol.file.allow=always", "submodule", "add",
            dependency.as_uri(), "dependency")
        git(self.remote, "commit", "-am", "Record submodule")
        dependency.rename(self.directory / "unavailable")
        report = self.verify()
        self.assertEqual(report["exit_code"], 2, report)
        self.assertEqual(report["stages"]["submodules"]["status"], "ERROR")
        self.assertEqual(report["stages"]["git_lfs"]["status"], "SKIPPED")

    def test_lfs_available_and_missing(self):
        try:
            git(self.remote, "lfs", "version")
        except subprocess.CalledProcessError:
            self.skipTest("Git LFS is required")
        create_demo(self.remote)
        content = b"fixture-doctor synthetic Git LFS content"
        oid = hashlib.sha256(content).hexdigest()
        (self.remote / ".gitattributes").write_text("*.bin filter=lfs diff=lfs merge=lfs -text\n")
        (self.remote / "content.bin").write_text(
            f"version https://git-lfs.github.com/spec/v1\noid sha256:{oid}\nsize {len(content)}\n", newline="\n")
        git(self.remote, "add", ".")
        git(self.remote, "commit", "-m", "Add LFS pointer")
        report = self.verify()
        self.assertEqual(report["exit_code"], 2, report)
        self.assertEqual(report["stages"]["git_lfs"]["status"], "ERROR")
        obj = self.remote / ".git/lfs/objects" / oid[:2] / oid[2:4] / oid
        obj.parent.mkdir(parents=True, exist_ok=True)
        obj.write_bytes(content)
        with patch.object(clone, "engine_version", side_effect=clone.VerificationError("Stop after resources")):
            report = self.verify()
        self.assertEqual(report["stages"]["git_lfs"]["status"], "PASS", report)
        self.assertEqual(report["stages"]["git_lfs"]["files_materialized"], 1)

    @unittest.skipUnless(os.environ.get("FIXTURE_DOCTOR_TEST_GODOT"), "Set FIXTURE_DOCTOR_TEST_GODOT")
    def test_real_engine_valid_project_and_zero_exit_runtime_error(self):
        godot = os.environ["FIXTURE_DOCTOR_TEST_GODOT"]
        create_demo(self.remote, "examples/platformer")
        options = ("--project-dir", "examples/platformer", "--godot", godot)
        project = self.remote / "examples/platformer"
        scene = project / "main.tscn"
        setting = project / "project.godot"
        scene.write_text(scene.read_text().replace("format=3]", 'format=3 uid="uid://b2myt50as6l0q"]'))
        setting.write_text(setting.read_text().replace("res://main.tscn", "uid://b2myt50as6l0q"))
        git(self.remote, "commit", "-am", "Configure a startup scene UID")
        commit = git(self.remote, "rev-parse", "HEAD")
        passed = self.verify(*options, "--ref", commit)
        self.assertEqual(passed["exit_code"], 0, passed)
        self.assertEqual(passed["commit"], commit)
        self.assertEqual(passed["stages"]["startup"]["resolved_main_scene"], "res://main.tscn")
        (project / "startup.gd").write_text(
            'extends Sprite2D\n\nfunc _ready():\n\tvar empty: Variant = null\n\tempty.runtime_error()\n',
            encoding="utf-8",
        )
        text = scene.read_text().replace("load_steps=2", "load_steps=3").replace(
            '[node name="Player"', '[ext_resource type="Script" path="res://startup.gd" id="2_script"]\n\n'
            '[node name="Player"')
        scene.write_text(text + 'script = ExtResource("2_script")\n', encoding="utf-8")
        git(self.remote, "add", ".")
        git(self.remote, "commit", "-m", "Runtime-only script error")
        failed = self.verify(*options)
        self.assertEqual(failed["stages"]["import"]["status"], "PASS", failed)
        self.assertEqual(failed["exit_code"], 1, failed)
        self.assertEqual(failed["stages"]["startup"]["exit_code"], 0, failed)
        self.assertTrue(any("SCRIPT ERROR" in line for line in failed["stages"]["startup"]["diagnostics"]), failed)


class EngineDiagnosticsTests(unittest.TestCase):
    @patch.object(clone, "execute")
    def test_error_on_stdout_with_exit_zero(self, execute):
        execute.return_value = clone.subprocess.CompletedProcess([], 0, b"\x1b[31mERROR: missing resource\x1b[0m\n", b"")
        stage = {}
        with self.assertRaises(clone.VerificationError) as failure:
            clone.engine_run("godot", Path("."), stage, 30)
        self.assertEqual(failure.exception.code, 1)
        self.assertEqual(stage["exit_code"], 0)
        self.assertEqual(stage["diagnostics"], ["ERROR: missing resource"])
