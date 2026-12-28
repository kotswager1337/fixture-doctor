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

    def test_release_106_import_metadata(self):
        from fixture_doctor.scan import check_reference
        self.write("Icon.svg", "")
        self.write("icon.svg", "")
        if len(list(self.root.glob("*.svg"))) < 2:
            self.skipTest("Filesystem does not allow colliding case")
        issues = []
        check_reference(self.root, "res://ICON.svg", lambda *args, **kwargs: issues.append(args))
        self.assertEqual(issues, [("CASE_CONFLICT", "Several entries match this segment: Icon.svg, icon.svg.")])
