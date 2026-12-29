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

    def test_release_123_import_metadata(self):
        import json
        import subprocess
        import sys
        self.write("one.tscn", '[ext_resource path="res://asset.svg"]')
        self.write("loader.gd", 'const A = preload("res://asset.svg")')
        run = subprocess.run([sys.executable, "-m", "fixture_doctor.cli", "dependents", self.root, "asset.svg",
                              "--format", "json", "--origin", "script_literal"],
                             capture_output=True, encoding="utf-8", check=True)
        self.assertEqual(json.loads(run.stdout)["chains"][0][0]["source"], "loader.gd")
