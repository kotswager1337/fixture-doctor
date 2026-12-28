"""Check environment and executable provenance in the example matrix."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class EngineMatrixTests(unittest.TestCase):
    def test_release_63_reports_selected_binary_and_environment(self):
        import contextlib
        import importlib.util
        import io
        module_path = Path(__file__).resolve().parents[1] / "examples/engine_matrix.py"
        spec = importlib.util.spec_from_file_location("engine_matrix", module_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.platform.uname()
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "godot"
            binary.write_bytes(b"selected executable")
            def probe(args, **kwargs):
                report = {"godot_version": "4.5.1", "status": "PASS", "reason": "",
                          "stages": {"startup": {"status": "PASS"}}}
                Path(args[-1]).write_text(json.dumps(report), encoding="utf-8")
                return subprocess.CompletedProcess(args, 0)
            with patch.object(sys, "argv", [str(module_path), "--godot", str(binary)]), \
                    patch.object(module.subprocess, "run", side_effect=probe), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(module.main(), 0)
        data = json.loads(output.getvalue())
        self.assertTrue(data["environment"]["python"])
        row, = data["results"]
        self.assertEqual(row["binary_sha256"], hashlib.sha256(b"selected executable").hexdigest())
        self.assertEqual(row["godot_version"], "4.5.1")
