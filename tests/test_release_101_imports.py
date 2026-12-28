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

    def test_release_101_import_metadata(self):
        before = {"schema_version": 1, "exit_code": 1, "findings": [{"source": "a.import", "code": "MISSING"}]}
        after = {"schema_version": 1, "exit_code": 0, "findings": []}
        self.assertEqual(imports.compare(before, after)["resolved"], [("a.import", "MISSING", "")])
        after["exit_code"] = 2
        self.assertFalse(imports.compare(before, after)["complete"])
        self.assertEqual(imports.compare(before, after)["resolved"], [])
