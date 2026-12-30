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

    def test_release_152_import_metadata(self):
        import json
        import shutil
        import subprocess
        import sys
        cli = shutil.which("fixture-doctor")
        if not cli:
            self.skipTest("An installed fixture-doctor entry point is required")
        suite = Path(__file__).resolve().parents[1] / "examples/release_demos.py"
        reports = self.root / "reports"
        subprocess.run([sys.executable, suite, "--cli", cli, "--reports", reports],
                       capture_output=True, check=True, timeout=90)
        rows = [json.loads(path.read_text(encoding="utf-8")) for path in reports.glob("*.json")]
        self.assertTrue(any(row.get("head_commit") for row in rows))
        self.assertTrue(any(row.get("failed_stage") == "resources" for row in rows))
