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

    def test_release_148_import_metadata(self):
        import subprocess
        import sys
        import tarfile
        archive = self.root / "bad.tar.gz"
        with tarfile.open(archive, "w:gz") as bundle:
            bundle.addfile(tarfile.TarInfo("test/.env"))
        script = Path(__file__).resolve().parents[1] / "examples/check_installed.py"
        run = subprocess.run([sys.executable, script, "--cli", sys.executable, "--sdist", archive],
                             capture_output=True, encoding="utf-8")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("Unexpected local material", run.stderr)
