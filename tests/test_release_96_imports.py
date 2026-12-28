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

    def test_release_96_import_metadata(self):
        self.write("one.svg.import", '[deps]\nsource_file="res://a.svg"\nsource_file="res://b.svg"\n')
        report = imports.inspect(self.root)
        self.assertEqual(report["exit_code"], 2)
        self.assertIn("at line 3", report["findings"][0]["detail"])
