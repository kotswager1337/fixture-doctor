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

    def test_release_124_import_metadata(self):
        import json
        import subprocess
        import sys
        root = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, root / "examples/dependency_benchmark.py", "--scenes", "2000"],
                             capture_output=True, encoding="utf-8", check=True)
        report = json.loads(run.stdout)
        self.assertEqual((report["dependent_count"], report["samples"]), (2000, 5))
