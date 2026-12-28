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

    def test_release_97_import_metadata(self):
        from unittest.mock import patch
        self.write("linked.svg.import", "")
        with patch.object(imports, "redirected", return_value=True):
            report = imports.inspect(self.root)
        self.assertEqual(report["skipped_redirections"], ["linked.svg.import"])
        self.assertEqual(report["checked_sidecars"], 0)
