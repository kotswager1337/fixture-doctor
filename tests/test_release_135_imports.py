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

    def test_release_135_import_metadata(self):
        import contextlib
        import io
        import json
        from argparse import Namespace
        from fixture_doctor.rules import run_cli
        self.write("rules.toml", '[rules]\nMISSING_RESOURCE="warning"\n')
        args = Namespace(rule="MISSING_RESOURCE", source="scene.tscn", rules=self.root / "rules.toml",
                         report=None, finding_id=None, line=None)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(run_cli(args), 0)
        self.assertEqual(json.loads(output.getvalue())["decision_source"], "configured")
