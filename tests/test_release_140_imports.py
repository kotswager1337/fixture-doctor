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

    def test_release_140_import_metadata(self):
        import json
        import subprocess
        import sys
        self.write("scene.tscn", '[ext_resource path="res://asset.svg"]')
        args = [sys.executable, "-m", "fixture_doctor.cli", "dependents", self.root, "asset.svg",
                "--format", "json", "--cache", str(self.root / "cache.json"), "--cache-stats"]
        rows = [json.loads(subprocess.run(args, check=True, capture_output=True, encoding="utf-8").stdout)
                for _ in range(2)]
        self.assertGreater(rows[1]["cache"]["hits"], rows[0]["cache"]["hits"])
        self.assertEqual(rows[1]["chains"], rows[0]["chains"])
