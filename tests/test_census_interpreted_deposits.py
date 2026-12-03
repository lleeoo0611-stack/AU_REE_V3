from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from zoneinfo import ZoneInfo

from au_ree_v3.census_interpreted_deposits import interpreted_deposit_facts
from au_ree_v3.contracts import canonical_json
from au_ree_v3.deposit_classification import APPROVED_LABELS
from au_ree_v3.documents import PDFDocument
from au_ree_v3.public_source_intake import RECEIPT_SCHEMA
from au_ree_v3.sources import ContentStore

CONFIG = Path(__file__).resolve().parents[1] / "config/research_profiles/census_interpreted_deposits_v1.json"
URL = "https://announcements.asx.com.au/asxpdf/20230428/pdf/45p5s75djkxgp7.pdf"


class CensusInterpretedDepositsTests(unittest.TestCase):
    def run_binding(self, *, scope="Pt Kidman area", cutoff="2026-12-01", registered_developer="Mt Monger Resources Limited",
                    affirmed=True, exact_response=True, registered_code="MTM"):
        spec = json.loads(CONFIG.read_bytes())
        binding, = spec["bindings"]
        native = binding["native_claim"]
        pid = binding["project_id"]
        project = SimpleNamespace(
            name=f"East Laverton REE Exploration Project — {scope}",
            developer=registered_developer, listing_code=registered_code,
        )
        with TemporaryDirectory() as directory:
            store = ContentStore(Path(directory))
            raw = b"%PDF fixture with exact pinned response"
            sha = store.put(raw)
            response = {"sha256": sha if exact_response else "e" * 64, "bytes": len(raw), "http_status": 200,
                        "final_url": URL, "response_mime": "application/pdf", "at": "2026-12-03T17:46:00+00:00"}
            row = {"url": URL, "status": "FETCHED", "response": response, "browser": None, "resources": {}}
            intake = store.put(canonical_json({"schema": RECEIPT_SCHEMA, "entries": [row]}).encode())
            binding.update(source_sha256=sha, recapture_intake_sha256=intake)
            edition = {"url": URL, "final_url": URL, "sha256": sha, "kind": "pdf",
                       "receipt_sha256": binding["archive_capture_sha256"], "source_key": "fixture",
                       "project_ids": [pid, "other"], "publication_date": None}
            cover = "\n".join(native[key]["quote"] for key in ("publication", "issuer"))
            statement = native["statement"]["quote"]
            if not affirmed:
                quote = statement.replace("contains significant", "may contain significant")
                native = binding["native_claim"] = deepcopy(native)
                native["statement"]["quote"] = quote
                for key in ("scope", "synonym"):
                    native[key]["context_quote"] = quote
                statement = quote
            doc = PDFDocument(sha, (cover, *("" for _ in range(8)), statement), "fixture edition")
            survey = SimpleNamespace(cas=store, document=lambda _: doc)
            return list(interpreted_deposit_facts(spec, {pid: [edition]}, {pid: project}, survey,
                                                 ZoneInfo("Asia/Taipei"), cutoff))

    def test_projects_only_the_natively_verified_subscope(self):
        (_, value, proof, fields), = self.run_binding()
        self.assertEqual(value, APPROVED_LABELS["iac"])
        self.assertEqual((proof["page"], fields["scope"], fields["statement_date"]),
                         (10, "Pt Kidman prospect area", "2023-04-28"))
        self.assertTrue(proof["metadata"]["display_only"])
        self.assertEqual(proof["metadata"]["temporal_decision"]["status"], "ELIGIBLE")
        self.assertEqual(len(proof["metadata"]["anchors"]), 5)

    def test_accepts_registry_name_without_legal_suffix_for_same_ticker(self):
        self.assertEqual(self.run_binding(registered_developer="Mt Monger Resources"), self.run_binding())

    def test_rejects_wrong_subscope_issuer_edition_and_post_cutoff(self):
        for kwargs in ({"scope": "Different prospect area"}, {"registered_developer": "Different Minerals Limited"},
                       {"registered_developer": "Mt Monger Resources", "registered_code": "HRE"},
                       {"exact_response": False}, {"cutoff": "2023-04-27"}, {"affirmed": False}):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(self.run_binding(**kwargs), [])
