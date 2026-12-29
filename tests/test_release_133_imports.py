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

    def test_release_133_import_metadata(self):
        from fixture_doctor.web import add_failed_request
        report = {"failed_requests": [], "omitted_failed_requests": 0}
        for number in range(60):
            add_failed_request(report, {"path": f"/{number}", "status": 404})
        add_failed_request(report, {"path": "/0", "status": 404})
        self.assertEqual(len(report["failed_requests"]), 50)
        self.assertEqual(report["omitted_failed_requests"], 10)
        self.assertEqual(report["failed_requests"][0]["count"], 2)
