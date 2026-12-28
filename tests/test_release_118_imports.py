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

    def test_release_118_import_metadata(self):
        from fixture_doctor.graph import compare_reports
        base = {"schema_version": 1, "target": "asset", "complete": True,
                "chains": [[{"source": "a", "line": 2, "target": "asset", "reference_type": "ext_resource"}]]}
        recent = {**base, "chains": []}
        self.assertEqual(compare_reports(base, recent)["removed"], [("a", 2, "asset", "ext_resource")])
        self.assertEqual(compare_reports(base, {**recent, "truncated": True})["removed"], [])
