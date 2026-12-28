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

    def test_release_107_import_metadata(self):
        from fixture_doctor.scan import scan
        self.write("script.gd", "extends Node\nfunc f():\n    return preload(path)\n")
        result = scan(self.root)
        finding, = result.findings
        self.assertEqual(finding.severity, "scope")
        self.assertIn("gdscript.preload", finding.hint)
