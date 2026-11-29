"""Exact-edition boundaries for shared extraction, evidence, and Census paths."""

from contextlib import closing
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from au_ree_v3.application import replay
from au_ree_v3.candidate_search import DDL, TextSpan
from au_ree_v3.census import accepted_resource_rows, table_alternatives
from au_ree_v3.composition_review import corroborated_aggregate
from au_ree_v3.contracts import Entity, ResearchRelease, Source
from au_ree_v3.contracts.temporal import TemporalEvidence
from au_ree_v3.documents import DocumentCache, DocumentError
from au_ree_v3.oxide_table_search import oxide_table_rows
from au_ree_v3.registry import load_registry
from au_ree_v3.resource_context import bind_context
from au_ree_v3.resource_display_witnesses import positioned_resource_records
from au_ree_v3.resource_extraction import narrative_ppm_total
from au_ree_v3.resource_policy import resource_flags
from au_ree_v3.resource_selection import primary_treo_cutoff_issue, resource_category_issue
from au_ree_v3.resource_sources import CapturedSource
from au_ree_v3.resource_statement_binding import reviewed_linked_resource
from au_ree_v3.store import Store


ROOT = Path(__file__).resolve().parents[1]
PROFILES = ROOT / "config/research_profiles"
MT_WELD = "fe26ac29c4773a5af95e909a1cd95ca1e9ad37c34560dfa72c1e9674e4c8a503"
COWALINYA = "39699576fe9ebe47225c083dc285d7a561b732ab357a9050a67472e89a5512aa"
WUDINNA = "89467aedb62238c6a98902633fba1bcaf4ccd0f081beaa736facf71533ac3864"
REDLINGS = "1417f7495f8101992bd14719c42975d83eaba067b83dda56aa93187e030c9d43"
WOLVERINE = "e29ab1305c8edb5bd1074806d5cf31c323c82cfd68c5c5b2e9b545137f09ccb0"


def binding(case_id):
    manifest = json.loads((PROFILES / "resource_bindings_v7.json").read_bytes())
    return next(row for row in manifest["bindings"] if row["case_id"] == case_id)


@unittest.skipUnless(os.environ.get("AU_REE_CONSOLIDATION_ASSETS"), "exact issuer PDF fixtures required")
class OriginalResearchBoundaries(unittest.TestCase):
    def original(self, digest):
        root = Path(os.environ["AU_REE_CONSOLIDATION_ASSETS"])
        original = next((path for path in (root / digest, root / "objects" / digest) if path.is_file()), None)
        self.assertIsNotNone(original, f"Missing exact original fixture {digest}")
        content = original.read_bytes()
        self.assertEqual(sha256(content).hexdigest(), digest)
        return original, content

    def test_mt_weld_census_keeps_the_selected_narrative_separate_from_table_summary(self):
        original, _ = self.original(MT_WELD)
        manifest = ROOT / "config/migration/mt_weld_resource_binding_v1.json"
        with TemporaryDirectory() as work:
            database = Path(work) / "research.sqlite"
            receipt = replay(manifest, original.parent, database, Path(work), code_commit="a" * 40)
            self.assertEqual(receipt["status"], "PASS")
            with Store(database) as store:
                release = store.get(ResearchRelease, receipt["release_id"])
                observations, cells, evidence = accepted_resource_rows(store, release, receipt["scope"])
        self.assertEqual({row["values"]["field"]: row["values"]["value"] for row in cells},
                         {"ore_mt": "106.6", "treo_grade_pct": "4.12", "contained_treo_kt": "4389.0"})
        observation_ids = {row["values"]["observation_id"] for row in observations}
        self.assertEqual(len(observation_ids), 3)
        for row in cells:
            self.assertEqual(set(row["values"]["observation_ids"]), observation_ids)
            self.assertEqual(row["values"]["source_sha256"], MT_WELD)
        alternative = table_alternatives(observations, evidence, receipt["scope"])
        grade, = (row["values"] for row in alternative if row["values"]["variable"] == "reported_resource_grade")
        self.assertEqual((grade["value"], grade["physical_page"], grade["selected_for_census"]), ("4.1", 2, False))

    def test_cowalinya_links_original_rows_then_applies_scope_and_time_gates(self):
        _, content = self.original(COWALINYA)
        document = DocumentCache().pdf(content, COWALINYA, 58)
        spec = binding("cowalinya-dated-inferred-resource-total")
        published = "2023-10-03"
        linked, = reviewed_linked_resource(document.pages, spec, published)
        self.assertEqual((linked.category, linked.effective_date, linked.cutoff, linked.cutoff_analyte),
                         ("INFERRED_ONLY", "2023-09-30", "400.0", "TREO-CeO2"))
        self.assertEqual(resource_flags(linked.category, linked.cutoff_analyte),
                         {"resource_confidence": "INFERRED_ONLY", "cutoff_basis": "TREO_EXCL_CEO2"})
        self.assertIsNotNone(resource_category_issue(linked.category))
        self.assertIsNone(resource_category_issue(linked.category, r1_v2=True))
        self.assertIsNone(primary_treo_cutoff_issue(linked.cutoff_analyte, linked.cutoff_unit, linked.cutoff, r1_v2=True))
        self.assertIsNotNone(primary_treo_cutoff_issue("NdPr", linked.cutoff_unit, linked.cutoff, r1_v2=True))
        source = Source(source_key=spec["source_key"], url=spec["approved_urls"][0], sha256=COWALINYA,
                        kind="pdf", source_version=COWALINYA, publication_date=published)
        proof = TemporalEvidence(COWALINYA, "PUBLISHER_EDITION_RECORD", published, source.url, COWALINYA)
        capture = CapturedSource(source, content, document, (proof,), None)
        project = Entity(kind="PROJECT", **spec["project"])
        case = {}
        governed, = bind_context(spec, project, capture, case, cutoff="2026-11-28", rules_sha="a" * 64)
        self.assertEqual(case["scientific_comparability"], "COMPATIBLE")
        self.assertEqual(governed.decision.status, "ELIGIBLE")
        self.assertEqual([(m.raw.raw_value, m.raw.chemical_basis, m.anchor.page) for m in governed.measurements],
                         [("158.9", "TREO", 16), ("870.3", "TREO", 16), ("138,290", "TREO", 1)])
        held, = bind_context(spec, project, replace(capture, proofs=()), {}, cutoff="2026-11-28", rules_sha="a" * 64)
        self.assertEqual({m.validation.outcome for m in held.measurements}, {"EVIDENCE_INSUFFICIENT"})
        with self.assertRaisesRegex(DocumentError, "LINKED_RESOURCE_POLICY_OR_PUBLICATION_UNBOUND"):
            reviewed_linked_resource(document.pages, spec, "2023-10-04")

    def test_wudinna_aggregate_pins_the_original_image_companion(self):
        _, content = self.original(WUDINNA)
        document = DocumentCache().pdf(content, WUDINNA, 15)
        spec = binding("wudinna-maiden-estimate")
        statement, = narrative_ppm_total(document.pages, spec, spec["publication_date"])
        aggregate, = corroborated_aggregate(document.pages, spec, statement, content, WUDINNA)
        self.assertEqual((aggregate.variable, aggregate.token, aggregate.raw_unit, aggregate.page),
                         ("mreo_ppm", "112", "ppm", 3))
        self.assertEqual(aggregate.chemical_basis, "PrNdDyTb_REO")
        companion = aggregate.evidence_context["reviewed_companion_image"]
        self.assertEqual((companion["physical_page"], companion["image_slot"]), (15, 2))
        revised = deepcopy(spec)
        revised["oxide_aggregate_review"]["image_sha256"] = "f" * 64
        with self.assertRaisesRegex(DocumentError, "REVIEWED_COMPOSITION_IMAGE_FINGERPRINT_MISMATCH"):
            corroborated_aggregate(document.pages, revised, statement, content, WUDINNA)

    def test_redlings_positioned_candidates_require_the_printed_row(self):
        _, content = self.original(REDLINGS)
        config = json.loads((PROFILES / "resource_table_geometry_review_v2.json").read_bytes())
        case = next(row for row in config["positioned_cases"] if "Redlings Inferred" in row["scope"]["text"])
        capture = case["capture_sha256"]
        editions = {capture: {
            "receipt_sha256": capture, "sha256": REDLINGS, "kind": "pdf", "project_ids": [case["project_id"]],
            "url": "https://announcements.asx.com.au/asxpdf/20250122/pdf/06dr1z91839kfx.pdf",
            "temporal_decision": {"status": "ELIGIBLE", "decision_id": capture},
        }}
        registry = load_registry(PROFILES / "project_registry_2026-11-28.json")
        arguments = {"editions": editions, "projects": {item.project_id: item for item in registry.projects},
                     "content": SimpleNamespace(read={REDLINGS: content}.__getitem__), "cache": DocumentCache()}
        rows = positioned_resource_records([case], **arguments)
        self.assertEqual({row["variable"]: (row["value_anchor"]["text"], row["native_unit"]) for row in rows},
                         {"ore_mt": ("11", "Mt"), "grade": ("1130", "ppm"), "contained_treo_kt": ("12,430", "t")})
        for row in rows:
            self.assertEqual(row["display_context"]["reported_cutoff"], "800 ppm TREO")
            self.assertIn("bbox (", row["value_anchor"]["locator"])
        revised = deepcopy(case)
        revised["cells"][0]["row_label"] = "700"
        with self.assertRaisesRegex(ValueError, "row label differs"):
            positioned_resource_records([revised], **arguments)

    def test_wolverine_oxide_search_returns_anchored_headers_for_only_the_bound_project(self):
        _, content = self.original(WOLVERINE)
        document = DocumentCache().pdf(content, WOLVERINE, 6)
        project = "AU-9bd8e5ed8408cd84d876"
        with closing(sqlite3.connect(":memory:")) as database:
            database.row_factory = sqlite3.Row
            database.executescript(DDL)
            database.execute("INSERT INTO sources VALUES (?, 'pdf', 'INDEXED', NULL, ?, 2)",
                             (WOLVERINE, document.runtime))
            database.execute("INSERT INTO source_projects VALUES (?, ?)", (WOLVERINE, project))
            for page in (5, 6):
                lines = document.pages[page - 1]
                span = TextSpan(f"PDF page {page}", lines, page, 1, len(lines.splitlines()))
                database.execute("INSERT INTO spans(span_id, source_sha256, locator, page, line_start, line_end, original_text)"
                                 " VALUES (?, ?, ?, ?, ?, ?, ?)",
                                 (span.span_id(WOLVERINE, document.runtime), WOLVERINE,
                                  span.locator, page, 1, span.line_end, lines))
            matches = list(oxide_table_rows(database, project, 10))
            self.assertEqual([row["page"] for row in matches], [5, 6])
            self.assertEqual(list(oxide_table_rows(database, project, 1)), matches[:1])
            self.assertEqual(list(oxide_table_rows(database, "unrelated", 10)), [])
        for row in matches:
            self.assertEqual(row["source_sha256"], WOLVERINE)
            self.assertEqual(row["interpretation"], "PRINTED_HEADERS_ONLY")
            self.assertEqual([anchor["species"] for anchor in row["oxide_header_anchors"]],
                             ["Pr6O11", "Nd2O3", "Tb4O7", "Dy2O3"])
            for anchor in row["oxide_header_anchors"]:
                self.assertEqual(row["original_text"][anchor["column"] - 1:anchor["end_column"]], anchor["token"])
