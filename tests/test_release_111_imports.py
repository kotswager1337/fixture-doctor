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

    def test_release_111_import_metadata(self):
        from fixture_doctor.scan import scan
        for name in ("b.gd", "a.gd"):
            self.write(name, "extends Node\n")
            self.write(name + ".uid", "uid://duplicate\n")
        self.write("scene.tscn", '[ext_resource path="res://a.gd" uid="uid://duplicate"]')
        item, = scan(self.root).uid_checks
        self.assertTrue(item["ambiguous"])
        self.assertEqual(item["uid_paths"], ["res://a.gd", "res://b.gd"])
