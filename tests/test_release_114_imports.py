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

    def test_release_114_import_metadata(self):
        from fixture_doctor.graph import dependency_chains
        from fixture_doctor.scan import scan
        sample = Path(__file__).resolve().parents[1] / "examples/dependency_demo"
        result = scan(sample)
        chains = list(dependency_chains(result.references, "missing.svg"))
        self.assertEqual([(chain[0].source, len(chain)) for chain in chains],
                         [("a.tscn", 2), ("b.tscn", 2), ("base.tscn", 1)])
