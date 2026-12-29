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

    def test_release_127_import_metadata(self):
        import json
        from argparse import Namespace
        from fixture_doctor.verify_artifact import verify
        self.write("data.bin", "data")
        self.write("meta.json", json.dumps({"sha256": "0"*64, "version": "old", "commit": "a"*40}))
        report = verify(Namespace(metadata=self.root / "meta.json", artifact=self.root / "data.bin",
                                  version="new", commit="b"*40))
        self.assertEqual(report["failures"], ["digest_mismatch", "version_mismatch", "commit_claim_mismatch"])
        self.assertEqual(report["expectations"]["version"], "new")
