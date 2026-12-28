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

    def test_release_98_import_metadata(self):
        self.write("icon.svg", "<svg/>")
        self.write("icon.svg.import", '[deps]\nsource_file="res://Icon.svg"\n')
        report = imports.inspect(self.root)
        mismatch, = [item for item in report["findings"] if item["code"] == "IMPORT_SOURCE_CASE_MISMATCH"]
        self.assertEqual(mismatch["found"], "res://icon.svg")
