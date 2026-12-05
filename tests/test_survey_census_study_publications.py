"""Keep native study completion leads separate from milestone validation."""

from unittest import TestCase

from au_ree_v3.documents import PDFDocument
from tools.survey_census_study_publications import study_completion_locations


class StudyPublicationSurveyTests(TestCase):
    def test_study_completion_leads_keep_scope_and_release_for_review(self):
        notes = (
            "PFS and New Resource Summary Complete\n"
            "The Pre-Feasibility Study (PFS) is complete and is being used to inform ongoing work.\n"
            "Planning for the Definitive Feasibility Study (DFS) has progressed.\n"
            "Commence Concept Definition Study (CDS or FS)    Completed\n"
            "The DFS has not been completed.\n"
            "The PFS is complete except for the mine plan.\n"
            "The BFS was completed."
        )
        document = PDFDocument("a" * 64, (notes, "The PFS has been completed."), "fixture")
        leads = list(study_completion_locations(document))
        self.assertEqual([(lead["page"], lead["line"], lead["stage"], lead["matched_clause"]) for lead in leads], [
            (1, 2, "PFS", "Pre-Feasibility Study (PFS) is complete"),
            (1, 7, "BFS", "BFS was completed"),
            (2, 1, "PFS", "PFS has been completed"),
        ])
        self.assertTrue(all(lead["evidence_role"] == "COMPLETION_CLAUSE_LEAD" and "published_at" not in lead for lead in leads))
