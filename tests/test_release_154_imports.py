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

    def test_release_154_import_metadata(self):
        import subprocess
        import sys
        root = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, root / "examples/full_release_demo.py", "--help"],
                             check=True, capture_output=True, encoding="utf-8")
        self.assertIn("--reports", run.stdout)
        from argparse import Namespace
        from fixture_doctor.desktop import run_desktop
        from fixture_doctor.graph import compare_reports
        self.assertEqual(run_desktop(Namespace(ready="READY", timeout=float("nan")))["exit_code"], 2)
        report = {"schema_version": 1, "target": "asset", "chains": []}
        with self.assertRaisesRegex(ValueError, "origin filter"):
            compare_reports(report, {**report, "origin_filter": ["script_literal"]})
        from fixture_doctor.scan import scan
        self.write("project.godot", 'config_version=5\n[internationalization]\nlocale/translation_remaps=\n')
        result = scan(self.root)
        self.assertEqual(result.exit_code, 2)
        finding, = result.findings
        self.assertEqual(finding.code, "PARSE_ERROR")
