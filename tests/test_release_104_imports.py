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

    def test_release_104_import_metadata(self):
        import subprocess
        import sys
        demo = Path(__file__).resolve().parents[1] / "examples/import_evidence.py"
        run = subprocess.run([sys.executable, demo, "--help"], capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0)
        self.assertIn("--godot", run.stdout)
