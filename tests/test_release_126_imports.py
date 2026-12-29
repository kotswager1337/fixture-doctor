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

    def test_release_126_import_metadata(self):
        import contextlib
        import io
        import json
        import zipfile
        from argparse import Namespace
        from fixture_doctor.pack import run_policy
        self.write("rule.toml", '[platform.win]\nrequired=[]\nformat="zip"\nmax_uncompressed_bytes=5\narchive_name="windows-*.zip"\n')
        bundle = self.root / "linux-game.zip"
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr("a", "1")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(run_policy(Namespace(contract=self.root / "rule.toml", archive=bundle, platform="win")), 1)
        self.assertEqual(json.loads(output.getvalue())["violations"], ["archive_name_mismatch"])
