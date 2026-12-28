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

    def test_release_108_import_metadata(self):
        from fixture_doctor.scan import scan
        self.write("scene.tscn", '[ext_resource type="Texture2D"\npath="res://absent.svg"\nid="1"]\n')
        item, = scan(self.root).findings
        self.assertEqual((item.code, item.line), ("MISSING_RESOURCE", 1))
