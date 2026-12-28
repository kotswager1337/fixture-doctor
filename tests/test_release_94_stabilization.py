import subprocess
import sys
import unittest
from pathlib import Path


class StabilizationTests(unittest.TestCase):
    def test_release_94_full_demo_has_a_clean_cli_entry_point(self):
        path = Path(__file__).resolve().parents[1] / "examples/full_release_demo.py"
        run = subprocess.run([sys.executable, str(path), "--help"], capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--reports", run.stdout)
