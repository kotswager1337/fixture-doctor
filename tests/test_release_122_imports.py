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

    def test_release_122_import_metadata(self):
        from fixture_doctor.graph import Reference, dependency_chains
        edges = [Reference("a.tscn", 1, "z.tscn", "ext_resource"), Reference("z.tscn", 1, "asset", "ext_resource")]
        chains = list(dependency_chains(edges, "asset", nearest_first=True))
        self.assertEqual([chain[0].source for chain in chains], ["z.tscn", "a.tscn"])
