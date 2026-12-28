import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path


class ExportDemoTests(unittest.TestCase):
    def test_release_92_export_demo_is_exposed(self):
        root = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, "examples/pilot_demo.py", "--help"], cwd=root,
                             capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("export", run.stdout)
        self.assertTrue((root / "examples/export_demo/runtime.json").is_file())
