import tempfile
import unittest
from pathlib import Path

from fixture_doctor import imports


class ImportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.write("project.godot", "config_version=5")

    def write(self, name, content):
        (self.root / name).write_text(content, encoding="utf-8")

    def test_release_147_import_metadata(self):
        import subprocess
        import sys
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.write("icon.svg", "")
        self.write("main.tscn", '[ext_resource path="res://Icon.svg"]')
        subprocess.run(["git", "-C", self.root, "add", "main.tscn"], check=True)
        self.write("local edit.txt", "keep this")
        command = [sys.executable, "-m", "fixture_doctor.cli"]
        plan = self.root / "plan.json"
        subprocess.run(command + ["suggest-fixes", self.root, "--save-plan", plan], capture_output=True, check=True)
        def status():
            return subprocess.check_output(["git", "-C", self.root, "status", "--porcelain"])
        before = status()
        subprocess.run(command + ["verify-fix", self.root, plan, "--source", "main.tscn"],
                       capture_output=True, check=True)
        self.assertEqual(status(), before)
        self.assertEqual((self.root / "local edit.txt").read_text(), "keep this")
