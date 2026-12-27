"""Browser integration for the trusted web diagnostics."""
import importlib.util
import os
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

from fixture_doctor.web import test_bundle as run_bundle


@unittest.skipUnless(os.environ.get("FIXTURE_DOCTOR_TEST_CHROMIUM") and importlib.util.find_spec("playwright"),
                     "Chromium and Playwright acceptance environment required")
class BrowserTests(unittest.TestCase):
    def test_release_75_records_console_errors_after_loading_the_page(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            page = root / "index.html"
            args = Namespace(bundle=root, entry="index.html", ready="fixtureReady",
                             chromium=Path(os.environ["FIXTURE_DOCTOR_TEST_CHROMIUM"]), timeout=10)
            page.write_text('<script>window.fixtureReady=true</script>', encoding="utf-8")
            self.assertEqual(run_bundle(args)["exit_code"], 0)
            page.write_text('<script>console.error("fixture error");window.fixtureReady=true</script>', encoding="utf-8")
            report = run_bundle(args)
        self.assertEqual(report["exit_code"], 1)
        self.assertEqual(report["reason"], "console_error")
        self.assertEqual(report["console_errors"], ["fixture error"])
        self.assertTrue(report["browser_version"])
