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

    def test_release_153_import_metadata(self):
        import json
        manifest = Path(__file__).resolve().parents[1] / "examples/public_corpus.json"
        rows = json.loads(manifest.read_text())
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum("missing_resource" in row for row in rows), 3)
