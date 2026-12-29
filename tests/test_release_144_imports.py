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

    def test_release_144_import_metadata(self):
        import json
        import shutil
        import subprocess
        import sys
        cli = shutil.which("fixture-doctor")
        if not cli:
            self.skipTest("An installed fixture-doctor entry point is required")
        root = Path(__file__).resolve().parents[1]
        reports = self.root / "onboarding-evidence"
        subprocess.run([sys.executable, root / "examples/pilot_demo.py", "onboarding",
                        "--cli", cli, "--reports", reports], capture_output=True, check=True, timeout=90)
        rows = [json.loads(path.read_text(encoding="utf-8")) for path in reports.glob("*.json")]
        self.assertEqual(sorted(row["exit_code"] for row in rows), [0, 1])
