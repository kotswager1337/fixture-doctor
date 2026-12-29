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

    def test_release_128_import_metadata(self):
        from argparse import Namespace
        from fixture_doctor.build_export import run_export
        report = run_export(Namespace(project=self.root, output=self.root / "invalid.bin", mode="pack",
                                      preset="Release", timeout=1, entry=None))
        self.assertEqual(report["reason"], "use_zip_or_pck")
        self.assertEqual(set(report["steps"].values()), {"skipped"})
