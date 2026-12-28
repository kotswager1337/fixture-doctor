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

    def test_release_113_import_metadata(self):
        import json
        from importlib.resources import files
        from jsonschema import Draft202012Validator
        schema = json.loads(files("fixture_doctor").joinpath("data", "dependents-v1.schema.json").read_text())
        validator = Draft202012Validator(schema)
        validator.validate({"schema_version": 1, "target": "target.svg", "complete": True, "chains": [[
            {"source": "scene.tscn", "line": 2, "target": "target.svg", "reference_type": "ext_resource"},
        ]]})
        self.assertFalse(validator.is_valid({"schema_version": 1, "target": "target.svg"}))
