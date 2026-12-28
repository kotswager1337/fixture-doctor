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

    def test_release_103_import_metadata(self):
        from fixture_doctor import project_policy
        self.write("rules.toml", '[project]\nrequired_import_sidecars=["res://icon.svg.import"]\n')
        policy = project_policy.load(self.root / "rules.toml")
        report = project_policy.inspect(self.root, policy)
        self.assertEqual(report["findings"][0]["rule"], "required_import_sidecars")
        self.write("icon.svg.import", "")
        self.assertEqual(project_policy.inspect(self.root, policy)["exit_code"], 0)
