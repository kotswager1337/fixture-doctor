import errno
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fixture_doctor import imports


class ImportTraversalTests(unittest.TestCase):
    def test_release_68_reports_walk_and_entry_errors_and_keeps_findings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "project.godot").touch()
            (root / "visible.svg.import").write_text(
                '[deps]\nsource_file="res://visible.svg"\n', encoding="utf-8",
            )

            def walk(path, *, followlinks, onerror):
                yield path, ["vanished"], ["missing.svg.import", "visible.svg.import"]
                blocked = root / "blocked"
                onerror(PermissionError(errno.EACCES, "Folder unavailable", str(blocked)))

            with patch.object(imports.os, "walk", side_effect=walk):
                report = imports.inspect(root)
        self.assertEqual(report["exit_code"], 2)
        self.assertEqual(report["checked_sidecars"], 1)
        self.assertEqual(
            {item["source"]: item["code"] for item in report["findings"]},
            {"blocked": "IMPORT_METADATA_UNREADABLE", "vanished": "IMPORT_METADATA_UNREADABLE",
             "missing.svg.import": "IMPORT_METADATA_UNREADABLE", "visible.svg.import": "IMPORT_SOURCE_MISSING"},
        )
