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

    def test_release_110_import_metadata(self):
        from fixture_doctor.rules import explain_finding
        report = {"schema_version": 4, "findings": [{"finding_id": "id", "source": "a.gd", "line": 2,
                                                    "severity": "scope", "hint": "Dynamic path"}]}
        self.assertEqual(explain_finding(report, "id", None)["scope_explanations"], ["Dynamic path"])
