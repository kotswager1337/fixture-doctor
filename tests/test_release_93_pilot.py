import json
import unittest
from pathlib import Path


class PublicPilotTests(unittest.TestCase):
    def test_release_93_adds_a_pinned_clean_gui_project(self):
        manifest = Path(__file__).resolve().parents[1] / "examples/public_corpus.json"
        sample, = (item for item in json.loads(manifest.read_text()) if item["id"] == "control-gallery")
        self.assertRegex(sample["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(sample["expected"]["exit_code"], 0)
        self.assertEqual(sample["expected"]["counts"]["references_checked"], 5)
