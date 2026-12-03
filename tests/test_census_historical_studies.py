"""Reserve renamed-study display for the verified historical asset and completed notice."""

from types import SimpleNamespace
from unittest import TestCase

from au_ree_v3.census_display_recovery import planned_production_dates
from au_ree_v3.census_historical_studies import _named_release, _renaming, linked_study_release
from au_ree_v3.documents import DocumentError, PDFDocument


class HistoricalStudyTests(TestCase):
    def test_filed_production_target_preserves_the_original_ligature_and_year(self):
        digest = "a" * 64
        annual = {"evidence": {"sha256": digest}, "scope": "Example DFS", "statement_date": "2025-02-01"}
        edition = {"receipt_sha256": "capture", "sha256": digest, "project_ids": ["example"],
                   "final_url": "https://example.org/study.pdf"}
        temporal = SimpleNamespace(status="ELIGIBLE", decision_id="decision")
        quote = "with ﬁrst production targeted from 2028 to meet a forecast shortfall."
        survey = SimpleNamespace(pages=lambda _: (quote,))
        (token, _, _, proof), = planned_production_dates([annual], {digest: edition}, survey, {"capture": temporal})
        self.assertEqual(token, "2028")
        self.assertEqual(proof["metadata"]["trigger"], "ﬁrst production targeted from 2028")

    def test_filed_release_needs_an_exclusive_same_edition_subarea_witness(self):
        digest = "a" * 64
        project = SimpleNamespace(project_id="pid", name="Example Project — Target scope")
        release = "Example Limited is pleased to announce the outcomes of a Definitive Feasibility Study for the Example Project."
        scope = ("The Definitive Feasibility Study referred to in this announcement has been undertaken to determine "
                 "the viability of the Example Project based solely on the development of the Target deposit.")
        cutoff = "2026-12-01"
        decision = {"status": "ELIGIBLE", "source_sha256": digest, "cutoff": cutoff,
                    "publication_date": "2025-09-15", "decision_id": "decision"}
        edition = {"sha256": digest, "receipt_sha256": "capture", "display_dated_capture_sha256": "capture",
                   "display_announcement_temporal_decision": decision}
        temporal = SimpleNamespace(status="ELIGIBLE", cutoff=cutoff)
        pin = {"project_id": "pid", "source_sha256": digest, "stage": "DFS", "release_page": 1, "release_quote": release,
               "scope_page": 2, "scope_quote": scope}

        def run(binding, active_edition=edition):
            doc = PDFDocument(digest, (release, binding), "fixture")
            profile = {"schema": "census-linked-study-sections-v1", "records": [{**pin, "scope_quote": binding}]}
            return linked_study_release(project, active_edition, doc, temporal, profile)

        stage, day, area, evidence = run(scope)
        self.assertEqual((stage, day, area), ("DFS", "2025-09-15", "Target"))
        self.assertEqual(evidence["study_scope_witness"]["page"], 2)
        self.assertIsNone(run(scope.replace("Target deposit.", "Target deposit and Another deposit.")))
        self.assertIsNone(run(scope.replace("solely ", "")))
        self.assertIsNone(run(scope.replace("Target deposit", "Other deposit")))
        self.assertIsNone(run(scope, {**edition, "display_dated_capture_sha256": "other capture"}))

    def test_study_claim_and_title_identify_the_same_completed_legacy_scope(self):
        scope = "Example Heavy Rare Earths Project"
        heading = f"SCOPING STUDY CONFIRMS DEVELOPMENT OPTIONS FOR {scope}"
        claim = (f"Example Limited is pleased to announce that the Scoping Study undertaken by Technical Associates "
                 f"confirms the business case for development of the {scope}.")
        self.assertTrue(_named_release("Scoping", scope, heading, claim))
        self.assertFalse(_named_release("PFS", scope, heading, claim))
        self.assertFalse(_named_release("Scoping", scope, heading.replace("Example", "Other"), claim))
        self.assertFalse(_named_release("Scoping", scope, heading, claim.replace("confirms", "would confirm")))
        self.assertFalse(_named_release("Scoping", scope, heading, claim.replace("undertaken", "to be undertaken")))

    def test_alias_witness_must_explicitly_name_the_registered_asset(self):
        sha = "a" * 64
        project = SimpleNamespace(project_id="fixed-project", name="Quartz Project")
        edition = {"sha256": sha, "source_key": "renaming", "project_ids": [project.project_id]}
        quote = "Quartz (formerly Example) deposit"
        witness = {"source_sha256":sha,"project_id":project.project_id,"physical_page":1,
                   "name":"Example","original_project_name":"Quartz","role":"FORMER_PROJECT_NAME","quote":quote}
        document = PDFDocument(sha, (quote,), "fixture")
        self.assertEqual(_renaming(project, document, edition, {"scope_witness":witness}).quote, quote)
        other = "Quartz West (formerly Example) deposit"
        with self.assertRaisesRegex(ValueError, "Renaming does not identify"):
            _renaming(project, document, edition, {"scope_witness":{**witness,"original_project_name":"Quartz West","quote":other}})
        with self.assertRaises(DocumentError):
            _renaming(project, PDFDocument(sha, ("Names are still unconfirmed.",), "fixture"), edition,
                      {"scope_witness":witness})
