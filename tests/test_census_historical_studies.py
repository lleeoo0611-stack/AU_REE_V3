"""Reserve renamed-study display for the verified historical asset and completed notice."""

from types import SimpleNamespace
from unittest import TestCase

from au_ree_v3.census_historical_studies import _named_release, _renaming
from au_ree_v3.documents import DocumentError, PDFDocument


class HistoricalStudyTests(TestCase):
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
