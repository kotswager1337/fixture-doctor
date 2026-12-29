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

    def test_release_131_import_metadata(self):
        import json
        import shutil
        import subprocess
        import sys
        cli = shutil.which("fixture-doctor")
        if not cli:
            self.skipTest("An installed fixture-doctor entry point is required")
        script = Path(__file__).resolve().parents[1] / "examples/desktop_signal_demo.py"
        run = subprocess.run([sys.executable, script, "--cli", cli], check=True, capture_output=True, encoding="utf-8")
        self.assertEqual(json.loads(run.stdout)["completed_steps"], ["boot", "data", "ready"])
