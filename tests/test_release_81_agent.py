import json
import subprocess
import sys
import unittest
from pathlib import Path


class AgentDemoTests(unittest.TestCase):
    def test_release_81_demo_executes_the_installed_cli_workflow(self):
        root = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, "examples/agent_repair_demo.py"], cwd=root,
                             capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["before"]["exit_code"], 1)
        self.assertEqual(report["after"]["exit_code"], 0)
        self.assertEqual(report["after"]["findings"], [])
