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

    def test_release_130_import_metadata(self):
        from fixture_doctor.matrix_report import aggregate
        self.write("win.json", '{"exit_code": 0, "reason": "ready"}')
        self.write("web.json", '{"exit_code": 1, "reason": "timeout"}')
        self.write("matrix.json", '[{"id":"a","platform":"windows","godot":"4.5","report":"win.json"},'
                   '{"id":"b","platform":"web","godot":"4.5","report":"web.json"}]')
        rows = aggregate(self.root / "matrix.json", details=True)["jobs"]
        self.assertEqual([row["evidence"]["reason"] for row in rows], ["ready", "timeout"])
