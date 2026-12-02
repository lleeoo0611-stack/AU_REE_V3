"""Exercise native logic for interpreted geology, dated report issuance and NdPr notes."""

from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

from au_ree_v3.contracts import Entity
from au_ree_v3.contracts.temporal import TemporalEvidence
from au_ree_v3.deposit_classification import (
    INTERPRETED_ROLE, INTERPRETED_SHA, load_deposit_routes, read_interpreted_deposit,
)
from au_ree_v3.development import (
    PUBLICATION_MILESTONE_POLICY, PUBLICATION_MILESTONE_ROLE, read_publication_milestone,
    review_development_language,
)
from au_ree_v3.documents import DocumentCache, DocumentError, PDFDocument
from au_ree_v3.forecast import NDPR_ONLY_NOTE_SCHEMA, _ndpr_note_cases
from au_ree_v3.project_attributes import (
    PUBLICATION_MILESTONE_SHA, _attribute_evidence, _project_attribute, _select_attributes,
    matches_public_attribute_role, validate_attribute_cell,
)
from au_ree_v3.sources import ContentStore, validate_edition_proofs


DIGEST = "a" * 64
EDITION = {
    "sha256": DIGEST, "source_key": "fixture", "source_version": DIGEST,
    "edition_id": "b" * 64, "kind": "pdf", "url": "https://issuer.example/release.pdf",
    "acquired_at": "2026-10-08T01:00:00+00:00", "reacquired_at": None,
}
PROOF = TemporalEvidence(DIGEST, "ARCHIVED_PUBLIC_CAPTURE", "2026-10-08", "fixture", "c" * 64)
PROJECT = Entity(entity_id="project", kind="PROJECT", native_namespace="test",
                 native_id="project", name="Quartz Project")
ISSUER = "Quartz Minerals Limited (ASX:QML)"
PUBLICATION = "ASX Release: 1st October 2026"


def interpreted_binding(quote):
    return {
        "page": 2, "interpreted_code": "CARBONATITE_HOSTED_REO",
        "statement": {"page": 2, "quote": quote}, "scope": {"page": 2, "quote": "Quartz"},
        "synonym": {"page": 2, "quote": "carbonatite dykes"},
        "issuer": {"page": 1, "quote": ISSUER},
        "publication": {"page": 1, "quote": "ASX Release: 1 October 2026", "date_token": "1 October 2026"},
        "region_fallback": {"start_line": 2, "end_line": 2, "column": 1},
    }


def milestone_fixture(action):
    quote = f"{ISSUER} {action} the Pre-Feasibility Study for Quartz Project"
    title = "Quartz Project Pre-Feasibility Study outcomes"
    result = "Mine life 12 years and 33% IRR."
    binding = {
        "scope_quote": "Quartz Project", "scope_quote_context": quote, "scope": "Quartz Project", "scope_kind": "PROJECT",
        "publication_date_token": "1st October 2026", "issuer_quote": ISSUER,
        "event_policy": PUBLICATION_MILESTONE_POLICY, "result_quote": result,
        "page": 1, "stage": "PFS", "publication_quote": PUBLICATION, "title_quote": title, "quote": quote,
    }
    document = PDFDocument(DIGEST, ("\n".join((PUBLICATION, title, quote, result)),), "test")
    return binding, document


class InterpretedDepositTests(unittest.TestCase):
    def test_uses_exact_region_when_native_page_quote_is_ambiguous(self):
        quote = "Quartz mineralisation is interpreted to be associated with carbonatite dykes"
        binding = interpreted_binding(quote)
        document = PDFDocument(DIGEST, (f"ASX Release: 1 October 2026 {ISSUER}", f"{quote}\n{quote}"), "test")
        claim = read_interpreted_deposit(binding, EDITION, document)
        self.assertEqual(claim.role, INTERPRETED_ROLE)
        self.assertEqual(claim.anchors[0].text_span["view"], "NATIVE_PDF_LAYOUT_REGION")
        repeated = {**binding, "region_fallback": {"start_line": 1, "end_line": 2, "column": 1}}
        with self.assertRaisesRegex(DocumentError, "NOT_UNIQUE_IN_LAYOUT"):
            read_interpreted_deposit(repeated, EDITION, document)

    def test_rejects_negation_comparison_and_speculation(self):
        clauses = ("is not comparable with carbonatite dykes", "may be hosted in carbonatite dykes",
                   "is comparable to deposits associated with carbonatite dykes",
                   "is not interpreted to be associated with carbonatite dykes")
        for clause in clauses:
            quote = f"Quartz mineralisation {clause}"
            document = PDFDocument(DIGEST, (f"ASX Release: 1 October 2026 {ISSUER}", quote), "test")
            with self.subTest(quote=quote), self.assertRaisesRegex(DocumentError, "NO_ASSERTED_SCOPED"):
                read_interpreted_deposit(interpreted_binding(quote), EDITION, document)

    def test_verified_competent_person_declaration_binds_the_project(self):
        quote = "Quartz mineralisation is interpreted to be associated with carbonatite dykes"
        author = "Dr Rivers MAusIMM is the Competent Person responsible for this interpretation at Quartz Project"
        binding = interpreted_binding(quote)
        del binding["issuer"]
        binding["competent_person"] = {"page": 3, "quote": author}
        binding["publication"]["quote"] = "Technical report published 1 October 2026"
        document = PDFDocument(DIGEST, (binding["publication"]["quote"], quote, author), "test")
        self.assertEqual(read_interpreted_deposit(binding, EDITION, document).role, INTERPRETED_ROLE)
        unbound = author.replace("Quartz Project", "Another Project")
        binding["competent_person"]["quote"] = unbound
        with self.assertRaisesRegex(DocumentError, "AUTHORITY_UNBOUND"):
            read_interpreted_deposit(binding, EDITION, replace(document, pages=(*document.pages[:2], unbound)))


class PublicationMilestoneTests(unittest.TestCase):
    def test_publication_date_is_completion_bound_in_selected_census_cell(self):
        binding, document = milestone_fixture("is pleased to release")
        assessment = _attribute_evidence(binding, "DEVELOPMENT_STAGE", PROJECT, EDITION, document,
                                         (PROOF,), "2026-11-28")
        self.assertEqual(assessment.assessment.policy_sha256, PUBLICATION_MILESTONE_SHA)
        self.assertEqual(assessment.assertion.role, PUBLICATION_MILESTONE_ROLE)
        selected, _ = _select_attributes({"case": assessment}, "f" * 64, "e" * 64, "d" * 64)
        fields = _project_attribute(assessment, selected[0][2], "c" * 64)
        cell = fields["project", "development_stage"]
        self.assertIn("不晚於", cell["value"])
        validate_attribute_cell({**cell, "project_id": "project", "column_id": "development_stage"})
        metadata = json.loads(cell["metadata_evidence"])
        self.assertEqual(metadata["completion_date_upper_bound"], "2026-10-01")
        self.assertTrue(matches_public_attribute_role("DEVELOPMENT_STAGE", "development_stage", cell["value"],
                                                     assessment.assertion.scope, metadata))
        self.assertFalse(matches_public_attribute_role(
            "DEVELOPMENT_STAGE", "development_stage", cell["value"], assessment.assertion.scope,
            {**metadata, "completion_date_upper_bound": "2026-09-30"},
        ))

    def test_planned_or_later_publication_is_not_current_verified_stage(self):
        binding, document = milestone_fixture("is pleased to announce it will release")
        with self.assertRaisesRegex(DocumentError, "PUBLICATION_OR_OUTCOME_UNBOUND"):
            read_publication_milestone(binding, EDITION, document, (PROOF,), "2026-11-28")
        binding, document = milestone_fixture("is pleased to release")
        later = read_publication_milestone(binding, EDITION, document, (PROOF,), "2026-09-30")
        self.assertEqual(later[-1].status, "INELIGIBLE")
        self.assertNotIn(PUBLICATION_MILESTONE_ROLE, {role for _, role, _ in review_development_language(binding["quote"])})


class NdPrCandidateNoteTests(unittest.TestCase):
    def test_note_requires_reviewed_ndpr_rate_without_companion_treo(self):
        settings = {"ndpr_only_notes": {"schema": NDPR_ONLY_NOTE_SCHEMA, "case_ids": ["a"]}}
        native = {"source_sha256": DIGEST, "study": "PFS", "status": "VERIFIED_SHADOW", "case_id": "a",
                  "scenario_context": {"chemical_basis": "NDPR_OXIDE", "product_basis": "NDPR_OXIDE"}}
        self.assertEqual(_ndpr_note_cases(settings, {"a": native}, (native,)), frozenset({"a"}))
        with self.assertRaisesRegex(ValueError, "independently reviewed"):
            _ndpr_note_cases(settings, {"a": native}, ())
        with self.assertRaisesRegex(ValueError, "other production basis"):
            _ndpr_note_cases(settings, {"a": {**native, "scenario_context": {
                "chemical_basis": "NDPR_AS_REPORTED", "product_basis": "RARE_EARTH_CONCENTRATE",
            }}}, (native,))
        with self.assertRaisesRegex(ValueError, "companion|suppress"):
            _ndpr_note_cases(settings, {"a": native, "b": {**native, "scenario_context": {
                "chemical_basis": "REO",
            }}}, (native,))


@unittest.skipUnless(os.getenv("AU_REE_PURPOSE_ATTRIBUTE_MANIFEST") and os.getenv("AU_REE_PURPOSE_ATTRIBUTE_ASSETS"),
                     "requires the frozen R79 exact source manifest and CAS")
class ExactPurposeAttributeTests(unittest.TestCase):
    def test_live_issuer_regions_and_report_results(self):
        config = Path(__file__).resolve().parents[1] / "config/research_profiles"
        manifest_bytes = Path(os.environ["AU_REE_PURPOSE_ATTRIBUTE_MANIFEST"]).read_bytes()
        manifest = json.loads(manifest_bytes)
        editions = {row["receipt_sha256"]: row for row in manifest["editions"]}
        routes = load_deposit_routes((config / "deposit_classification_v7.json").read_bytes(),
                                     sha256(manifest_bytes).hexdigest())
        governed = [binding for _, binding in routes if binding.get("decision") == 19]
        milestones = json.loads((config / "development_milestone_bindings_v11.json").read_bytes())
        governed += [{**row, "event_policy": PUBLICATION_MILESTONE_POLICY, "scope_kind": "PROJECT"}
                     for row in milestones["publication_milestone_bindings"]]
        cache = DocumentCache()
        store = ContentStore(Path(os.environ["AU_REE_PURPOSE_ATTRIBUTE_ASSETS"]))
        for binding in governed:
            with self.subTest(case=binding["case_id"]):
                edition = editions[binding["receipt_sha256"]]
                proof = validate_edition_proofs(store, edition, ZoneInfo("Asia/Taipei"))
                last_page = max([binding["page"], *(binding[key]["page"] for key in ("issuer", "competent_person", "publication")
                                                    if key in binding)])
                document = cache.pdf(store.read(edition["sha256"]), edition["sha256"], last_page)
                entity = replace(PROJECT, entity_id=binding["project_id"], native_id=binding["project_id"])
                kind = "DEPOSIT_TYPE" if binding.get("decision") == 19 else "DEVELOPMENT_STAGE"
                assessed = _attribute_evidence(binding, kind, entity, edition, document, proof, "2026-11-28")
                self.assertEqual(assessed.assessment.verdict, "VALIDATED")
                self.assertEqual(assessed.assessment.policy_sha256,
                                 INTERPRETED_SHA if kind == "DEPOSIT_TYPE" else PUBLICATION_MILESTONE_SHA)


if __name__ == "__main__":
    unittest.main()
