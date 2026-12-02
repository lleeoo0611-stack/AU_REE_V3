import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from au_ree_v3.research_verification import Step, execute, verify_result


class ResearchCheckTest(TestCase):
    def test_candidate_and_replay_must_match_exact_science(self):
        with TemporaryDirectory() as directory:
            receipt = Path(directory) / "replay.json"
            payload = {"status": "PASS", "F4": "PASS", "actual": {"census.csv": "observed"}}
            receipt.write_text(json.dumps(payload))
            step = Step("replay_a", (), receipt)
            verify_result(step, {"census.csv": "observed"})
            with self.assertRaisesRegex(ValueError, "differs"):
                verify_result(step, {"census.csv": "different"})

    def test_stale_receipt_cannot_make_command_pass(self):
        with TemporaryDirectory() as directory:
            receipt = Path(directory) / "oracle.json"
            receipt.write_text('{"status":"PASS"}')
            step = Step("oracle", (sys.executable, "-c", "pass"), receipt)
            result = execute((step,), expected={"census.csv": "expected"})
            self.assertEqual(result["status"], "FAIL")
            self.assertIn("did not refresh", result["stages"][0]["detail"])
