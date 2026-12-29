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

    def test_release_138_import_metadata(self):
        import json
        from fixture_doctor.baseline import compare
        item = {"code":"MISSING","source":"a","reference":"res://b","reference_type":None,"found":None}
        for name, count in (("before", 2), ("after", 1)):
            self.write(name, json.dumps({"schema_version":1,"problems":[{**item,"count":count}]}))
        self.assertEqual(compare(self.root / "before", self.root / "after")["removed"], [{**item,"count":1}])
