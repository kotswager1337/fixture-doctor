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

    def test_release_139_import_metadata(self):
        import json
        from importlib.resources import files
        from jsonschema import Draft202012Validator
        schema = json.loads(files("fixture_doctor").joinpath("data", "dependents-v1.schema.json").read_text())
        self.assertTrue(Draft202012Validator(schema).is_valid(
            {"schema_version":1,"target":"asset","complete":True,"chains":[], "extra":{"future":1}}))
