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

    def test_release_117_import_metadata(self):
        from fixture_doctor.graph import Reference, shortest_alternatives
        edges = [Reference(source, 1, target, "ext_resource") for source, target in
                 (("scene", "a"), ("scene", "b"), ("a", "asset"), ("b", "asset"))]
        alternatives = [chain[0].target for chain in shortest_alternatives(edges, "asset")
                        if chain[0].source == "scene"]
        self.assertEqual(alternatives, ["a", "b"])
