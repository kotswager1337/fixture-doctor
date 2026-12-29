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

    def test_release_146_import_metadata(self):
        import subprocess
        import sys
        project = self.root / "Zażółć Demo"
        project.mkdir()
        (project / "project.godot").touch()
        (project / "icon.svg").touch()
        scene = project / "my scene.tscn"
        scene.write_text('[ext_resource path="res://Icon.svg"]', encoding="utf-8")
        run = subprocess.run([sys.executable, "-m", "fixture_doctor.cli", "suggest-fixes", str(project)],
                             capture_output=True, encoding="utf-8", check=True)
        self.assertIn("my scene.tscn", run.stdout)
        self.assertIn("res://icon.svg", run.stdout)
        self.assertIn("res://Icon.svg", scene.read_text(encoding="utf-8"))
