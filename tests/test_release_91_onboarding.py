import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class OnboardingTests(unittest.TestCase):
    def test_release_91_first_pr_walkthrough_has_rejected_and_repaired_commits(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            evidence = Path(directory) / "evidence-onboarding"
            run = subprocess.run([sys.executable, "examples/pilot_demo.py", "onboarding", "--reports", str(evidence)],
                                 cwd=root, capture_output=True, encoding="utf-8")
            self.assertEqual(run.returncode, 0, run.stderr)
            rows = [json.loads(path.read_text(encoding="utf-8")) for path in evidence.glob("*.json")]
        self.assertEqual(sorted(row["exit_code"] for row in rows), [0, 1])
        self.assertEqual(len({row["stages"]["review"]["report"]["head_commit"] for row in rows}), 2)
