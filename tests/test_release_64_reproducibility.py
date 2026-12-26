"""Compare full check diagnostics across interpreter hash seeds."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path


class ReproducibilityTests(unittest.TestCase):
    def test_release_64_check_output_stable_between_hash_seeds(self):
        root = Path(__file__).resolve().parents[1]
        reports = []
        for seed in ("1", "101"):
            run = subprocess.run(
                [sys.executable, "-m", "fixture_doctor.cli", "check", "examples/fail", "--format", "json"],
                cwd=root, env={**os.environ, "PYTHONHASHSEED": seed},
                capture_output=True, encoding="utf-8",
            )
            self.assertEqual(run.returncode, 1, run.stderr)
            reports.append(json.loads(run.stdout))
        self.assertEqual(reports[0], reports[1])
        self.assertEqual(reports[0]["counts"]["problems"], 3)
