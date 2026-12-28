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

    def test_release_102_import_metadata(self):
        self.write("icon.svg.import", '[remap]\nimporter="texture"\n[deps]\nsource_file="res://icon.svg"\n')
        report = imports.inspect(self.root)
        self.assertEqual(report["sidecars_by_importer"], {"texture": 1})
        self.assertEqual(report["findings_by_directory"], {".": 1})
