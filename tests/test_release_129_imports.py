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

    def test_release_129_import_metadata(self):
        from argparse import Namespace
        from fixture_doctor.desktop import run_desktop
        self.write("unusable.bin", "This is intentionally not an executable")
        args = Namespace(executable=self.root / "unusable.bin", ready="READY", timeout=1,
                         bundle=None, argument=[], sha256="0"*64)
        self.assertEqual(run_desktop(args)["reason"], "digest_mismatch")
