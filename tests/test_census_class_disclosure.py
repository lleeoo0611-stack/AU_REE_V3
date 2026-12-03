from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_class_disclosure import inferred_only_evidence, unpopulated_display_status
from au_ree_v3.documents import PDFDocument


class InferredDisclosureTests(unittest.TestCase):
    def review(self, body, *, alternate_class=False, verified=True, shared=False):
        sha = "a" * 64
        evidence = {"sha256": sha, "page": 1, "url": "https://example.com/resource.pdf"}
        status = {"category": "INFERRED_ONLY", "statement_id": "selected",
                  "scope": "Example Mineral Resource at 800 ppm TREO", "evidence": evidence}
        mass = {**status, "badges": ["VERIFIED"] if verified else [], "temporal_decision_id": "b" * 64}
        entries = {"mre_status": [status], "inf_ore_mt": [mass]}
        if alternate_class:
            entries["mi_ore_mt"] = [{"value": "11"}]
        source = PDFDocument(sha, (body,), "test")
        pids = ["project", "other"] if shared else ["project"]
        survey = SimpleNamespace(document=lambda digest: source if digest == sha else None,
                                 editions={sha: [{"project_ids": pids}]})
        with patch("au_ree_v3.census_class_disclosure.index_scope_aliases", return_value=("Example",)):
            return inferred_only_evidence(entries, SimpleNamespace(project_id="project"), survey)

    def test_affirmative_class_limited_to_the_verified_statement(self):
        text = "Example project. The Example Mineral Resource is entirely Inferred."
        record = self.review(text)
        self.assertEqual(record["quote"], "The Example Mineral Resource is entirely Inferred.")
        self.assertEqual(record["statement_id"], "selected")
        self.assertEqual(record["class"], "INFERRED_ONLY")
        self.assertIsNone(self.review(text, alternate_class=True))
        self.assertIsNone(self.review(text, verified=False))
        self.assertIsNone(self.review(text, shared=True))

    def test_uncertain_class_and_other_subject_do_not_make_an_absence(self):
        self.assertIsNone(self.review("Example resource may be entirely Inferred."))
        self.assertIsNone(self.review("The Unrelated Mineral Resource is entirely Inferred."))
        self.assertIsNone(self.review("Example Project. The Unrelated Mineral Resource is entirely Inferred."))
        self.assertIsNone(self.review("Example. The Mineral Resource is not entirely Inferred."))

    def test_legacy_candidate_has_priority_over_absence(self):
        column = {"id": "mi_ore_mt", "applicability": "RESOURCE_ESTIMATE"}
        self.assertEqual(unpopulated_display_status(column, {}, (), True, False, False, True),
                         ("NOT_REPORTED", "SOURCE_NOT_DISCLOSED", ()))
        self.assertEqual(unpopulated_display_status(column, {}, (), True, False, True, True),
                         ("NEEDS_VERIFICATION", "EVIDENCE_UNBOUND", ()))
