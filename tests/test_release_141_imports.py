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

    def test_release_141_import_metadata(self):
        import json
        import subprocess
        import sys
        for name in ("Zażółć Demo", "Étage B"):
            (self.root / name).mkdir()
            self.write(f"{name}/project.godot", "config_version=5")
            self.write(f"{name}/main.tscn", '[ext_resource path="res://asset.svg"]')
        args = [sys.executable, "-m", "fixture_doctor.cli", "check-all", self.root, "--format", "json"]
        results = [subprocess.run(args + ["--jobs", jobs], capture_output=True, encoding="utf-8")
                   for jobs in ("1", "3")]
        self.assertEqual([run.returncode for run in results], [1, 1])
        self.assertEqual(results[0].stdout, results[1].stdout)
        self.assertEqual({row["project"] for row in json.loads(results[0].stdout)["projects"]},
                         {".", "Zażółć Demo", "Étage B"})
