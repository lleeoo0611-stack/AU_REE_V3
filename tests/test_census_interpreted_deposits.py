from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from au_ree_v3.census_interpreted_deposits import dated_host_facts, interpreted_deposit_facts
from au_ree_v3.census_public_disclosures import exact_archived_government_pdf
from au_ree_v3.contracts import canonical_json
from au_ree_v3.contracts.temporal import TemporalEvidence
from au_ree_v3.deposit_classification import APPROVED_LABELS, matches_reported_mineral_sands, reported_geological_host
from au_ree_v3.documents import PDFDocument
from au_ree_v3.public_source_intake import RECEIPT_SCHEMA
from au_ree_v3.sources import ContentStore

CONFIG = Path(__file__).resolve().parents[1] / "config/research_profiles/census_interpreted_deposits_v1.json"
URL = "https://announcements.asx.com.au/asxpdf/20230428/pdf/45p5s75djkxgp7.pdf"
SEDIMENTARY_CONFIG = CONFIG.with_name("census_named_sedimentary_hosts_v1.json")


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

    def test_carbonatite_host_needs_affirmative_resource_and_calendar_month(self):
        host = ("Drilling at Example has defined multiple carbonatite complexes hosting niobium-dominant "
                "mineralisation with strong rare earth element (REE) anomalism.")
        resource = ("The May 2025 Inferred Mineral Resource Estimate confirmed a significant REE endowment alongside "
                    "high-grade niobium, reported as Total Rare Earth Oxides (TREO).")
        self.assertEqual(reported_geological_host(f"{host} {resource}"), "CARBONATITE_HOSTED_REO")
        for candidate in (host, f"{host} {resource.replace('May', 'Possible')}",
                          f"{host.replace('has defined', 'may define')} {resource}"):
            with self.subTest(candidate=candidate):
                self.assertIsNone(reported_geological_host(candidate))

    def test_drilling_establishes_clay_host_but_leaching_does_not(self):
        reported = "To date, drill results at Example are defining a ~2km wide zone of near surface clay hosted REE."
        self.assertEqual(reported_geological_host(reported), "iac")
        self.assertIsNone(reported_geological_host(reported.replace("are defining", "could define")))
        self.assertIsNone(reported_geological_host(reported.replace("clay hosted", "ionic")))
        self.assertIsNone(reported_geological_host("Leaching tests on samples from Example showed REE recoveries."))

    def test_sand_lithology_requires_the_local_heavy_mineral_witness(self):
        first = "The Example deposit is hosted by fine grained, silty sands of the Local Sands."
        second = ("The stratigraphic position and fine grain size distribution of the Heavy Mineral "
                  "is indicative that the sediments were laid down in a lower energy marine setting.")
        self.assertTrue(matches_reported_mineral_sands(f"{first} {second}", "HEAVY_MINERAL_SANDS"))
        self.assertFalse(matches_reported_mineral_sands(first, "HEAVY_MINERAL_SANDS"))
        self.assertFalse(matches_reported_mineral_sands(f"{first} The heavy minerals nearby may be related.",
                                                       "HEAVY_MINERAL_SANDS"))

    def test_public_archive_requires_matching_native_bytes_and_preserves_taipei_bound(self):
        url = "https://planning.vic.gov.au/files/example.pdf"
        lookup = "https://archive.org/wayback/available?url=https%3A%2F%2Fplanning.vic.gov.au%2Ffiles%2Fexample.pdf"
        stamp = "20250410162949"
        archived = f"https://web.archive.org/web/{stamp}id_/{url}"
        catalog = {"url": url, "archived_snapshots": {"closest": {
            "timestamp": stamp, "url": f"http://web.archive.org/web/{stamp}/{url}", "available": True, "status": "200"}}}
        with TemporaryDirectory() as directory:
            store = ContentStore(Path(directory))

            def capture(request, sha, mime, size):
                response = {"at": "2026-12-05T05:00:00+00:00", "http_status": 200,
                            "sha256": sha, "bytes": size, "response_mime": mime, "final_url": request}
                row = {"url": request, "status": "FETCHED", "response": response, "browser": None, "resources": {}}
                return store.put(canonical_json({"schema": RECEIPT_SCHEMA, "entries": [row]}).encode())

            pdf = b"%PDF original"
            sha = store.put(pdf)
            raw = canonical_json(catalog).encode()
            spec = {"url": url, "source_sha256": sha, "archive_lookup_url": lookup,
                    "intake_sha256": capture(url, sha, "application/pdf", len(pdf)),
                    "archive_intake_sha256": capture(archived, sha, "application/pdf", len(pdf)),
                    "archive_lookup_intake_sha256": capture(lookup, store.put(raw), "application/json", len(raw))}
            edition, proof = exact_archived_government_pdf(store, spec, ZoneInfo("Asia/Taipei"))
            self.assertEqual((edition["url"], proof.public_on, proof.source_sha256), (url, "2025-04-11", sha))
            replacement = b"%PDF different edition"
            spec["archive_intake_sha256"] = capture(archived, store.put(replacement), "application/pdf", len(replacement))
            with self.assertRaisesRegex(ValueError, "same PDF edition"):
                exact_archived_government_pdf(store, spec, ZoneInfo("Asia/Taipei"))

    def test_frozen_host_pins_keep_scope_issuer_and_edition_distinct(self):
        pid, sha, capture = "fixture", "a" * 64, "b" * 64
        project = SimpleNamespace(name="Example REE Project — Review", developer="Review Minerals Limited",
                                  listing_code="REV")
        quote = "Example drillhole assays confirm significant clay hosted REE"
        month = "14 June 2023"
        issuer, ticker = "Review Minerals Limited", "ASX: REV"
        document = PDFDocument(sha, (f"{issuer} ({ticker})\n{month}\n{quote}",), "fixture")
        survey = SimpleNamespace(cas=None, document=lambda _: document)
        edition = {"sha256": sha, "project_ids": [pid], "receipt_sha256": capture, "source_key": "fixture",
                   "kind": "pdf", "final_url": URL, "acquired_at": "2026-11-28T00:00:00Z"}
        pin = {"project_id": pid, "source_sha256": sha, "capture_sha256": capture, "scope": "Example", "page": 1,
               "quote": quote, "issuer_qualifier": "Review", "publication": {"page": 1, "quote": month},
               "issuer": {"page": 1, "quote": issuer}, "ticker": {"page": 1, "quote": ticker}}
        proof = TemporalEvidence(sha, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-28", "test capture", capture)

        def evaluate(*, pin=pin, edition=edition, project=project, cutoff="2026-12-01"):
            with patch("au_ree_v3.census_interpreted_deposits.validate_edition_proofs", return_value=(proof,)):
                return list(dated_host_facts([pin], {pid: [edition]}, {pid: project}, survey,
                                             ZoneInfo("Asia/Taipei"), cutoff))

        (_, label, evidence, _), = evaluate()
        self.assertEqual(label, APPROVED_LABELS["iac"])
        self.assertEqual(evidence["published_at"], "")
        self.assertEqual(evidence["metadata"]["report_date"], "2023-06-14")
        self.assertEqual(evidence["metadata"]["exact_public_by"], "2026-11-28")
        self.assertEqual(evaluate(edition={**edition, "publication_date": "2023-06-12"}), [])
        self.assertEqual(evaluate(edition={**edition, "project_ids": [pid, "neighbor"]}), [])
        self.assertEqual(evaluate(pin={**pin, "capture_sha256": "c" * 64}), [])
        self.assertEqual(evaluate(pin={**pin, "scope": "Neighbor"}), [])
        self.assertEqual(evaluate(cutoff="2026-11-27"), [])
        self.assertEqual(evaluate(project=SimpleNamespace(**{**vars(project), "listing_code": "RVT"})), [])
        self.assertEqual(evaluate(project=SimpleNamespace(**{
            **vars(project), "name": "Example REE Project — Northern prospect",
        })), [])

    def test_rejects_wrong_subscope_issuer_edition_and_post_cutoff(self):
        for kwargs in ({"scope": "Different prospect area"}, {"registered_developer": "Different Minerals Limited"},
                       {"registered_developer": "Mt Monger Resources", "registered_code": "HRE"},
                       {"exact_response": False}, {"cutoff": "2023-04-27"}, {"affirmed": False}):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(self.run_binding(**kwargs), [])

    def test_named_deposit_needs_both_verified_witnesses_within_the_cutoff(self):
        sedimentary = json.loads(SEDIMENTARY_CONFIG.read_bytes())
        binding, = (row for row in sedimentary["bindings"] if "stratigraphic_host" in row)
        pid, sha = binding["project_id"], binding["source_sha256"]
        project = SimpleNamespace(name=binding["registered_name"], developer="Iluka Resources Limited")
        edition = {"source_key": "fixture", "kind": "pdf", "sha256": sha, "project_ids": [pid],
                   "receipt_sha256": binding["capture_sha256"], "final_url": URL, "url": URL,
                   "acquired_at": "2026-11-28T00:00:00Z"}
        temporal = TemporalEvidence(sha, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-28", "test capture", "a" * 64)
        cover = "\n".join((binding["issuer"]["context"], binding["title"], binding["printed_date"], binding["quote"]))
        host = binding["stratigraphic_host"]
        geology = "\n".join((host["start"], host["quote"], host["end"]))

        def facts(page=geology, cutoff="2026-12-01", pin=binding):
            document = PDFDocument(sha, (cover, page), "fixture")
            survey = SimpleNamespace(cas=None, document=lambda _: document)
            spec = {"schema": "census-interpreted-deposits-v1", "bindings": []}
            with patch("au_ree_v3.census_interpreted_deposits.validate_edition_proofs", return_value=(temporal,)):
                return list(interpreted_deposit_facts(
                    spec, {pid: [edition]}, {pid: project}, survey, ZoneInfo("Asia/Taipei"), cutoff,
                    sedimentary={**sedimentary, "bindings": [pin]},
                ))

        (_, value, evidence, context), = facts()
        self.assertEqual(value, APPROVED_LABELS["HEAVY_MINERAL_SANDS"])
        self.assertEqual(context["scope"], "WIM100")
        self.assertEqual(evidence["metadata"]["exact_public_by"], "2026-11-28")
        self.assertIn(host["quote"], [anchor["quote"] for anchor in evidence["metadata"]["anchors"]])
        self.assertEqual(facts(page=geology.replace(host["quote"], "A sand deposit exists regionally.")), [])
        self.assertEqual(facts(page=geology.replace(host["quote"], f"WIM50. {host['quote']}")), [])
        self.assertEqual(facts(cutoff="2026-11-27"), [])
        self.assertEqual(facts(pin={**binding, "code": "placer"}), [])
