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

    def test_release_142_import_metadata(self):
        import contextlib
        import io
        import json
        from argparse import Namespace
        from unittest.mock import patch
        from fixture_doctor import projects
        child = self.root / "other"
        child.mkdir()
        (child / "project.godot").touch()
        scan = projects.scan
        def flaky(project, **kwargs):
            if project == child:
                raise PermissionError("test access failure")
            return scan(project, **kwargs)
        with patch.object(projects, "scan", side_effect=flaky), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(projects.run_cli(Namespace(root=self.root, config=None, shard=None, format="json", jobs=2)), 2)
        good, bad = json.loads(output.getvalue())["projects"]
        self.assertEqual((good["exit_code"], bad["exit_code"]), (0, 2))
