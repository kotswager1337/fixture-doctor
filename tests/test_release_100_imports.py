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

    def test_release_100_import_metadata(self):
        cache = self.root / ".godot" / "imported"
        cache.mkdir(parents=True)
        (cache / "invalid.import").write_text("invalid", encoding="utf-8")
        report = imports.inspect(self.root)
        self.assertEqual(report["scope"], {"generated_cache": "excluded", "runs_importer": False})
        self.assertEqual(report["checked_sidecars"], 0)
