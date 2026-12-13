"""Public byte-bound evidence chain; no live requests or private CAS required."""

from collections import Counter
from pathlib import Path
import json
import unittest

from research.census_recovery.materialize import load, rebuild, as_json, digest


ROOT = Path(__file__).resolve().parents[1] / "docs/research"


def verified(obj):
    if isinstance(obj, dict):
        if obj.get("formal_key") and "VERIFIED" in obj.get("badges", ()):
            yield tuple(obj["formal_key"]), digest(as_json(obj))
        for item in obj.values():
            yield from verified(item)
    elif isinstance(obj, list):
        for item in obj:
            yield from verified(item)


class CensusIncrementalTest(unittest.TestCase):
    def test_public_display_replay(self):
        board = load(ROOT / "census_candidate_r344.json.gz")
        original = Counter(verified(board))
        self.assertEqual(91, len({key for key, _ in original}))
        for tag in ("r345", "r346", "r347"):
            with self.subTest(tag=tag):
                path = ROOT / f"census_evidence_{tag}.json.gz"
                summary = json.loads((ROOT / f"round_summary_{tag}.json").read_bytes())
                self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
                proof = load(path)
                board = rebuild(board, proof)
                self.assertEqual(summary["candidate_id"], board["candidate_id"])
                self.assertEqual(original, Counter(verified(board)))
                self.assertEqual(93, len(board["projects"]))
                self.assertTrue(all(len(p["cells"]) == 45 for p in board["projects"]))
        cells = Counter(c["status"] for p in board["projects"] for c in p["cells"].values())
        self.assertEqual((1967, 161), (cells["PRESENT"], cells["NOT_APPLICABLE"]))

    def test_reject_spliced_and_modified_deltas(self):
        base = load(ROOT / "census_candidate_r344.json.gz")
        with self.assertRaisesRegex(ValueError, "wrong predecessor"):
            rebuild(base, load(ROOT / "census_evidence_r347.json.gz"))
        proof = load(ROOT / "census_evidence_r345.json.gz")
        proof["additions"][0]["entry"]["value"] = "unwitnessed"
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            rebuild(base, proof)
