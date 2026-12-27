import subprocess
import sys
import unittest
from pathlib import Path


class CleanInstallTests(unittest.TestCase):
    def test_release_90_installed_checker_help(self):
        sample = Path(__file__).resolve().parents[1] / "examples/check_installed.py"
        run = subprocess.run([sys.executable, str(sample), "--help"], capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--sdist", run.stdout)
