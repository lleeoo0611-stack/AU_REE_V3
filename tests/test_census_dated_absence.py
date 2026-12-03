from contextlib import nullcontext
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from au_ree_v3.census_display_statement_context import reviewed_dated_resource_absence
from au_ree_v3.table_geometry import PositionedText


class DatedResourceAbsenceTests(TestCase):
    def review(self, *, as_of="2023-12-04", cutoff="2026-12-01", publisher_scope="Rankin Dome",
               with_estimate=False, with_conflict=False):
        sha = "a" * 64
        project = SimpleNamespace(project_id="rankin")
        policy = {
            "schema": "census-dated-absence-witnesses-v1",
            "records": [{
                "project_id": project.project_id, "sha256": sha, "scope": "Rankin Dome",
                "reported_on": "2023-12-04", "physical_page": 12, "bbox": [300, 700, 540, 750],
            }],
        }
        evidence = {
            "sha256": sha, "published_at": as_of,
            "metadata": {
                "exploration_date_role": "ISSUER_RESULTS_PUBLICATION_DATE",
                "assertion": {
                    "project_id": project.project_id, "scope_kind": "PROJECT", "scope": publisher_scope,
                    "event_date": as_of, "source_sha256": sha,
                },
            },
        }
        entries = {"development_stage": [{"value": "A1", "evidence": evidence}]}
        if with_estimate:
            entries["mre_scope"] = [{"value": "An older, reported estimate"}]
        text = "program is at an early exploration stage"
        if with_conflict:
            text += " except for the initial estimate"
        lines = [
            [PositionedText("Data spacing", (40, 721, 110, 730)),
             PositionedText("No mineral resource has been estimated as current", (327, 721, 535, 730))],
            [PositionedText("Results", (102, 731, 150, 741)),
             PositionedText(text, (327, 731, 535, 741))],
        ]
        store = SimpleNamespace(read=lambda _: b"original")
        scoped = {sha: {"sha256": sha, "receipt_sha256": "b" * 64,
                        "final_url": "https://announcements.asx.com.au/asxpdf/20231204/pdf/05example.pdf"}}
        qualified = {"b" * 64: SimpleNamespace(status="ELIGIBLE", source_sha256=sha, cutoff=cutoff, decision_id="decision")}
        method = "au_ree_v3.census_display_statement_context.open_table_geometry"
        with patch(method, return_value=nullcontext(SimpleNamespace(word_lines=lambda page: lines))):
            return reviewed_dated_resource_absence(
                entries, {"census_dated_absence_witnesses_v1": policy}, project, scoped,
                SimpleNamespace(cas=store), qualified, cutoff,
            )

    def test_historical_fact_reads_only_the_original_statement_column(self):
        value, proof, context = self.review()
        self.assertEqual(value, "2023-12-04 原報尚未估算")
        self.assertEqual(proof["quote"], "No mineral resource has been estimated as current program is at an early exploration stage")
        self.assertEqual((proof["page"], proof["published_at"]), (12, "2023-12-04"))
        self.assertEqual(context["scope"], "Rankin Dome")

    def test_date_project_conflict_or_existing_estimate_prevents_projection(self):
        self.assertIsNone(self.review(as_of="2024-02-01"))
        self.assertIsNone(self.review(cutoff="2023-12-03"))
        self.assertIsNone(self.review(publisher_scope="Beachcomber"))
        self.assertIsNone(self.review(with_estimate=True))
        self.assertIsNone(self.review(with_conflict=True))
