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

    def test_release_134_import_metadata(self):
        import subprocess
        import sys
        run = subprocess.run([sys.executable, "-m", "fixture_doctor.cli", "test-web", "--help"],
                             check=True, capture_output=True, encoding="utf-8")
        self.assertIn("--chromium", run.stdout)
