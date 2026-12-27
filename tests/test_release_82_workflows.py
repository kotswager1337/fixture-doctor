import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class WorkflowTests(unittest.TestCase):
    def test_release_82_keeps_negative_demo_reports_and_commit_evidence(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            run = subprocess.run([sys.executable, "examples/release_demos.py", "--reports", str(output)],
                                 cwd=root, capture_output=True, encoding="utf-8")
            self.assertEqual(run.returncode, 0, run.stderr)
            reports = [json.loads(path.read_text(encoding="utf-8")) for path in output.glob("*.json")]
            self.assertGreaterEqual(len(reports), 2)
            self.assertTrue(any(report.get("head_commit") for report in reports))
            self.assertTrue(any(report["exit_code"] == 1 for report in reports))
        ci = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        release = (root / ".github/workflows/verify-release.yml").read_text(encoding="utf-8")
        self.assertIn("if: always()", ci)
        self.assertIn("path: demo-reports/", ci)
        self.assertIn("artifacts/revisions.txt", release)
        self.assertIn("path: artifacts/", release)
