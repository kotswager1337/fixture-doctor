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

    def test_release_112_import_metadata(self):
        from fixture_doctor.graph import Reference, describe_edge
        info = describe_edge(Reference("project.godot", 5, "fr.svg", "localization.remap.fr"))
        self.assertEqual((info["source"], info["line"], info["locale"]), ("project.godot", 5, "fr"))
