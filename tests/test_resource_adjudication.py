"""Verify source-owned cutoff designations and exact historical estimate reaffirmation."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import json
import os
from tempfile import TemporaryDirectory
import unittest

from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.census_science import census_science_views
from au_ree_v3.contracts import ResearchRelease
from au_ree_v3.documents import DocumentError, PDFDocument
from au_ree_v3.fresh_observations import extract_sources
from au_ree_v3.resource_adjudication import (
    PRIMARY_REPORTED_CUTOFF, REAFFIRMED_ESTIMATE, reaffirmed_estimate, reported_primary_cutoff,
)
from au_ree_v3.resource_measurements import ResourceCell, ResourceStatement
from au_ree_v3.resource_policy import RESOURCE_POLICY_V4_SHA256
from au_ree_v3.resource_selection import _preferred_native_report
from au_ree_v3.store import Store

REPORT_SHA = "a" * 64
ORIGINAL_SHA = "b" * 64
SCOPE = "Example rare earth project Mineral Resource Estimate"
CUTOFF = {"value": "1000", "unit": "ppm", "analyte": "TREO"}
EFFECTIVE = "2024-05-10"
RESTATED_QUOTE = "The Mineral Resource estimate for Example rare earth project remains unchanged."


def measurement(variable, value, unit):
    context = {"native_table_binding": {"value_anchor": {"physical_page": 1, "line": 3, "text": value},
                                        "contextual_holds": ["ESTIMATE_DATE_EVIDENCE_UNBOUND"]}}
    return ResourceCell(variable, value, unit, 1, "Table 2", "Total", variable, "Total 10.0 0.2",
                        material_basis="WHOLE_ORE", chemical_basis="TREO",
                        evidence_issue="ESTIMATE_DATE_EVIDENCE_UNBOUND", evidence_context=context)


def estimate(ore="10.0", grade="0.2", unit="%", effective=None):
    return ResourceStatement(SCOPE, "1000", effective, True, (
        measurement("ore_mt", ore, "Mt"),
        measurement("grade", grade, unit),
    ), cutoff_unit="ppm", treo_members=tuple(sorted(TOTAL_REO_15)), reporting_standard="JORC 2012",
        resource_class="MINERAL_RESOURCE")


def original(statement):
    validated = tuple(SimpleNamespace(
        validation=SimpleNamespace(outcome="VALIDATED"),
        anchor=SimpleNamespace(to_dict=lambda cell=cell: {"source_sha": ORIGINAL_SHA, "page": cell.page}),
        raw=SimpleNamespace(variable=cell.variable, raw_value=cell.token, raw_unit=cell.raw_unit),
    ) for cell in statement.measurements)
    return SimpleNamespace(source=SimpleNamespace(sha256=ORIGINAL_SHA, url="https://example.edu/original.pdf",
                                                 publication_date="2024-05-20"),
                           statement=statement, statement_id="original",
                           decision=SimpleNamespace(status="ELIGIBLE", to_dict=lambda: {"status": "ELIGIBLE"}),
                           measurements=validated)


class ResourceAdjudicationTests(unittest.TestCase):
    def test_reaffirmation_preserves_restatement_and_uses_the_original_effective_date(self):
        document = PDFDocument(REPORT_SHA, (RESTATED_QUOTE,), "test-native")
        review = {"scope_reference": "Example rare earth project", "page": 1, "quote": RESTATED_QUOTE}
        initial = original(estimate(grade="2,000", unit="ppm", effective=EFFECTIVE))
        accepted = reaffirmed_estimate(document, review, estimate(), initial, "2025-11-22")
        proof = accepted.reaffirmed_estimate_evidence
        self.assertEqual(accepted.effective_date, EFFECTIVE)
        self.assertEqual(accepted.research_flags, (REAFFIRMED_ESTIMATE,))
        self.assertEqual(proof["source_sha256"], REPORT_SHA)
        self.assertEqual(proof["original_source_sha256"], ORIGINAL_SHA)
        self.assertEqual(proof["measurements"][1]["original_reported_value"], "2,000")
        self.assertTrue(all(cell.evidence_issue is None for cell in accepted.measurements))
        extra = replace(initial.statement, measurements=(*initial.statement.measurements,
                          measurement("contained_treo_kt", "20", "kt TREO")))
        subset = reaffirmed_estimate(document, review, estimate(), original(extra), "2025-11-22")
        self.assertEqual({cell.variable for cell in subset.measurements}, {"ore_mt", "grade"})
        with self.assertRaisesRegex(DocumentError, "EFFECTIVE_DATE"):
            reaffirmed_estimate(document, review, estimate(), original(estimate()), "2025-11-22")
        with self.assertRaisesRegex(DocumentError, "QUANTITIES_OR_SCOPE_DIFFER"):
            reaffirmed_estimate(document, review, estimate(ore="11"), initial, "2025-11-22")
        with self.assertRaisesRegex(DocumentError, "PUBLICATION_ORDER"):
            reaffirmed_estimate(document, review, estimate(), initial, "2024-05-01")

    def test_cutoff_requires_a_unique_original_reported_or_base_case_label(self):
        cases = {
            "The Mineral Resource estimate for Example rare earth project has been reported at a 1,000 ppm TREO cut-off grade.": True,
            "The Mineral Resource for Example rare earth project at 1,000 ppm TREO cutoff (base case).": True,
            "The Mineral Resource for Example rare earth project was not reported at a 1,000 ppm TREO cutoff.": False,
            "The Mineral Resource for Example rare earth project at 1,000 ppm TREO cutoff.": False,
            "The Mineral Resource for Example rare earth project at 1,000 ppm TREO cutoff or 1,200 ppm TREO cutoff.": False,
        }
        for quote, valid in cases.items():
            with self.subTest(quote=quote):
                doc = PDFDocument(REPORT_SHA, (quote,), "test-native")
                review = {"scope_reference": "Example rare earth project", "page": 1, "quote": quote}
                if valid:
                    result = reported_primary_cutoff(doc, review, scope=SCOPE, cutoff=CUTOFF)
                    self.assertEqual((result["amount"], result["witness"]["physical_page"]), ("1000", 1))
                else:
                    with self.assertRaises(DocumentError):
                        reported_primary_cutoff(doc, review, scope=SCOPE, cutoff=CUTOFF)

    def test_alternative_cutoff_selection_does_not_fall_back_or_cross_scope(self):
        basis = estimate()
        option = lambda statement: SimpleNamespace(
            source=SimpleNamespace(sha256=REPORT_SHA), scope=SimpleNamespace(name=statement.scope),
            statement=statement, statement_id="statement", research_use="CENSUS_RESOURCE_OBSERVATION",
        )
        other = option(replace(basis, cutoff="1200"))
        left = option(basis)
        self.assertEqual(_preferred_native_report([left, other], extended_methods=True)[1],
                         "ISSUER_REPORTED_BASE_CUTOFF_REQUIRED")
        primary = option(replace(basis, reported_base_cutoff_evidence={"proof": True}))
        self.assertEqual(_preferred_native_report([primary, other], extended_methods=True), (primary, None))
        unrelated = option(replace(basis, cutoff="1200", scope="Different lease Mineral Resource"))
        self.assertIsNone(_preferred_native_report([primary, unrelated], extended_methods=True)[0])

    def test_exact_publisher_designations_are_bound_even_when_other_qualification_differs(self):
        manifest, assets = (os.environ.get(name) for name in
                            ("AU_REE_RESOURCE_METHOD_MANIFEST", "AU_REE_RESOURCE_METHOD_ASSETS"))
        if not manifest or not assets:
            self.skipTest("Exact governed Splinter Rock CAS and manifest are required")
        versioned = json.loads(Path("config/research_profiles/resource_bindings_v11.json").read_bytes())
        case_ids = {"splinter-rock-reported-base-cutoff-resource", "jupiter-september-2026-direct-resource",
                    "redlings-maiden-cited-cutoff-resource"}
        versioned["bindings"] = [item for item in versioned["bindings"] if item["case_id"] in case_ids]
        with TemporaryDirectory() as folder:
            path = Path(folder)
            selected = path / "bindings.json"
            selected.write_text(json.dumps(versioned))
            result = extract_sources(selected, Path(manifest), Path(assets), path / "store.sqlite", path / "audit",
                                     code_commit="a" * 40, resource_policy_sha256=RESOURCE_POLICY_V4_SHA256)
            with Store(path / "store.sqlite", trusted_temporal_evidence_ids=result["trusted_temporal_evidence_ids"]) as store:
                release = store.get(ResearchRelease, result["release_id"])
                presence = census_science_views(store, release, ("有TREO資源估計",))["verified_resource_presence"]
        redlings = presence["AU-12cc237ae66c7a6508ca"]
        self.assertEqual(redlings["value"], "是")
        self.assertIsNone(redlings["statement"]["effective_date"])
        self.assertEqual(redlings["statement"]["effective_date_upper_bound"], "2025-01-22")
        decisions = {item["case_id"]: item for item in result["census_resource_admission"]}
        admission = decisions["splinter-rock-reported-base-cutoff-resource"]
        self.assertNotEqual(admission["verdict"], "SELECTED")
        self.assertEqual(admission["reported_base_cutoff_evidence"]["witness"]["physical_page"], 3)
        self.assertIn(PRIMARY_REPORTED_CUTOFF, admission["research_flags"])
        self.assertEqual({row["raw_value"] for row in admission["observations"]}, {"682", "1,338"})
        accepted = decisions["jupiter-september-2026-direct-resource"]
        self.assertEqual(accepted["verdict"], "SELECTED")
        self.assertEqual(accepted["reported_base_cutoff_evidence"]["witness"]["physical_page"], 18)
        self.assertIn(PRIMARY_REPORTED_CUTOFF, accepted["research_flags"])
        self.assertEqual({row["raw_value"] for row in accepted["observations"]}, {"1.7", "1,700"})
