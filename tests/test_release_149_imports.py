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

    def test_release_149_import_metadata(self):
        import json
        import subprocess
        import sys
        path = Path(__file__).resolve().parents[1] / "examples/environment_evidence.py"
        run = subprocess.run([sys.executable, path, "--cli", sys.executable],
                             check=True, capture_output=True, encoding="utf-8")
        self.assertTrue(json.loads(run.stdout)["python"])
