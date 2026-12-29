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

    def test_release_136_import_metadata(self):
        import json
        from fixture_doctor.history import summarize
        for name in ("abc", "xyz"):
            self.write(name+".json", json.dumps({"schema_version":4,"exit_code":0,
                                                 "new":[],"existing":[],"project_dir":name}))
        with self.assertRaisesRegex(ValueError, "same project"):
            summarize([f"1={self.root/'abc.json'}", f"2={self.root/'xyz.json'}"])
