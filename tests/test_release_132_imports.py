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

    def test_release_132_import_metadata(self):
        import importlib.util
        import os
        from argparse import Namespace
        from fixture_doctor.web import test_bundle
        chrome = os.environ.get("FIXTURE_DOCTOR_TEST_CHROMIUM")
        if not chrome or not importlib.util.find_spec("playwright"):
            self.skipTest("Chromium and Playwright acceptance environment required")
        self.write("index.html", '<img src="https://invalid.example/blocked.png?secret=test">'
                   '<script>globalThis.ready=true</script>')
        report = test_bundle(Namespace(bundle=self.root, entry="index.html", ready="ready",
                                       timeout=4, chromium=Path(chrome)))
        self.assertEqual(report["blocked_external_hosts"], ["invalid.example"])
        self.assertFalse(report["failed_requests"])
