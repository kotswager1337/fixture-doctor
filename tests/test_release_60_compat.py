"""Replay configuration and reports captured with released wheels."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).with_name("compatibility")


class CompatibilityTests(unittest.TestCase):
    def cli(self, *args, expected=0):
        result = subprocess.run(
            [sys.executable, "-m", "fixture_doctor.cli", *map(str, args)],
            cwd=ROOT, capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, expected, result.stderr)
        return result.stdout

    def test_release_60_reads_existing_rules_and_baseline(self):
        old = json.loads((FIXTURES / "check-v0.58.0.json").read_text(encoding="utf-8"))
        actual = json.loads(self.cli(
            "check", "examples/fail", "--rules", FIXTURES / "rules-v0.58.0.toml",
            "--baseline", FIXTURES / "baseline-v0.58.0.json", "--format", "json",
        ))
        self.assertEqual(actual["schema_version"], old["schema_version"])
        self.assertEqual(actual["exit_code"], old["exit_code"])
        for field in ("counts", "findings", "baseline", "rule_decisions"):
            self.assertEqual(actual[field], old[field], field)

    def test_release_60_renders_reports_from_two_prior_releases(self):
        with tempfile.TemporaryDirectory() as directory:
            for minor in (55, 58):
                with self.subTest(minor=minor):
                    source = FIXTURES / f"check-v0.{minor}.0.json"
                    sarif = json.loads(self.cli("sarif", source))
                    codes = {item["ruleId"] for item in sarif["runs"][0]["results"]}
                    self.assertEqual(codes, {"CASE_MISMATCH", "MACHINE_PATH", "MISSING_RESOURCE"})
                    if minor == 58:
                        rows = sarif["runs"][0]["results"]
                        case_mismatch, = (item for item in rows if item["ruleId"] == "CASE_MISMATCH")
                        self.assertEqual(case_mismatch["level"], "warning")
                    html = Path(directory) / f"report-{minor}.html"
                    self.cli("html-report", source, "--output", html)
                    self.assertIn("MISSING_RESOURCE", html.read_text(encoding="utf-8"))
