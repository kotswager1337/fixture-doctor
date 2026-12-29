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

    def test_release_137_import_metadata(self):
        import json
        from fixture_doctor.history import summarize
        files = []
        for number, present in enumerate((True, False, True)):
            path = self.root / str(number)
            path.write_text(json.dumps({"schema_version":4,"exit_code":int(present),
                "findings":[{"finding_id":"f","severity":"problem"}] if present else []}))
            files.append(f"{number}={path}")
        self.assertEqual(summarize(files)["releases"][-1]["reappeared"], ["f"])
