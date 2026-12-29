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

    def test_release_145_import_metadata(self):
        import contextlib
        import io
        from argparse import Namespace
        from fixture_doctor import project_policy, rules
        self.write("bad.toml", "[project")
        with contextlib.redirect_stderr(io.StringIO()) as output:
            self.assertEqual(project_policy.run_cli(Namespace(project=self.root, policy=self.root / "bad.toml")), 2)
            result = rules.run_cli(Namespace(rule="MISSING_RESOURCE", source="scene.tscn",
                                  rules=self.root / "bad.toml", report=None, finding_id=None, line=None))
        self.assertEqual(result, 2)
        self.assertNotIn("Traceback", output.getvalue())
