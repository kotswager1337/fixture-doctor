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

    def test_release_116_import_metadata(self):
        from fixture_doctor.graph import Reference, cycle_edges
        edges = [Reference("a", 1, "b", "ext_resource"),
                 Reference("b", 1, "a", "ext_resource"),
                 Reference("a", 2, "target", "ext_resource"),
                 Reference("isolated", 1, "isolated", "ext_resource")]
        self.assertEqual([(edge.source, edge.target) for edge in cycle_edges(edges, "target")], [("a", "b")])
