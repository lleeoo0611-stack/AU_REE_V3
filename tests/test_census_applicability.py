from datetime import date
import json
from pathlib import Path
import unittest
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from au_ree_v3.census_applicability import (
    A1_INDEX_NEGATIVE,
    ISSUER_NEGATIVE,
    _basis,
    _index_review,
    applies_to,
    explicit_absence_quotes,
)
from au_ree_v3.census_metadata import CensusMetadata, load_projection_policy
from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
from au_ree_v3.development import bind_native_quote
from au_ree_v3.documents import PDFDocument
from au_ree_v3.fresh_census import _enrich_cell, validate_projected_cell
from au_ree_v3.issuer_publication import file_url, index_url
from au_ree_v3.registry import load_census_columns
from au_ree_v3.web_publication import _check_applicability_evidence, _evidence

CONFIG = Path(__file__).resolve().parents[1] / "config" / "research_profiles"


def _index(*rows):
    payload = {
        "data": {
            "symbol": "ABC", "displayName": "Example Minerals", "xid": "123",
            "items": [
                {"date": instant, "documentKey": f"2924-03{index:05}-2A{index:06}",
                 "headline": "Activities quarterly report"}
                for index, instant in enumerate(rows, 1)
            ],
        },
    }
    return {"code": "ABC", "body": json.dumps(payload), "url": index_url("ABC"), "sha256": "a" * 64}


class TestCensusApplicability(unittest.TestCase):
    def test_affirmative_no_resource_requires_the_exact_project_and_assertion(self):
        aliases = ("Atlas Project",)
        for quote in (
            "The Atlas Project does not currently host any Mineral Resources.",
            "No Mineral Resource estimates have been completed for the Atlas Project.",
        ):
            assert list(explicit_absence_quotes(quote, aliases)) == [
                (aliases[0], quote.rstrip(".")),
            ]
        for quote in (
            "No Mineral Resource estimates have been completed for the Other Project.",
            "No Mineral Resources were included in the Ore Reserve for the Atlas Project.",
            "No changes were made to the Mineral Resource estimate at Atlas Project.",
            "If the Atlas Project has no Mineral Resource estimate.",
            "The issuer disputes that the Atlas Project has no Mineral Resource estimate.",
            "It is not true that the Atlas Project has no Mineral Resource estimate.",
            "The press claimed: The Atlas Project has no Mineral Resource estimate.",
            "The Atlas Project does not have a Mineral Resource estimate in this announcement.",
            "The Atlas Project does not have a Mineral Resource estimate for its eastern exploration target.",
        ):
            assert not list(explicit_absence_quotes(quote, aliases))

    def test_issuer_index_absence_requires_full_window_and_native_review_of_every_announcement(self):
        settings = SimpleNamespace(research_cutoff=date(2026, 11, 28), timezone=ZoneInfo("Asia/Taipei"))
        news = "2026-05-21T00:00:00+00:00"
        newer = "2026-11-29T00:00:00+00:00"
        older = "2025-11-28T00:00:00+00:00"
        scope = ("Atlas Project",)
        self.assertEqual(_index_review(_index(newer, news), settings, {}, None, None, scope)["reason"],
                         "ISSUER_INDEX_WINDOW_INCOMPLETE")
        complete = _index(newer, news, older)
        self.assertEqual(_index_review(complete, settings, {}, None, None, scope)["reason"],
                         "ISSUER_INDEX_ANNOUNCEMENTS_UNAVAILABLE")
        key = json.loads(complete["body"])["data"]["items"][1]["documentKey"]
        edition = {"final_url": file_url(key), "sha256": "a" * 64, "receipt_sha256": "b" * 64}
        content = SimpleNamespace(read=lambda _: b"exact")
        native = SimpleNamespace(pages=("The company announced exploration for the Atlas Project.",))
        cache = SimpleNamespace(pdf=lambda *_: native)
        reviewed = _index_review(complete, settings, {key: edition}, content, cache, scope)
        assert reviewed["reason"] == A1_INDEX_NEGATIVE
        assert reviewed["reviewed_announcements"][0]["source_sha256"] == edition["sha256"]
        native.pages = ("The Mineral\nResource for the Atlas Project is reported here.",)
        self.assertEqual(_index_review(complete, settings, {key: edition}, content, cache, scope)["reason"],
                         "ISSUER_INDEX_SCOPE_OR_MRE_UNRESOLVED")
        native.pages = ("",)
        self.assertEqual(_index_review(complete, settings, {key: edition}, content, cache, scope)["reason"],
                         "ISSUER_INDEX_SCOPE_OR_MRE_UNRESOLVED")

    def test_scientific_applicability_does_not_apply_to_other_display_purposes(self):
        rule = "REQUIRE_AFFIRMATIVE_PURPOSE_SPECIFIC_INAPPLICABILITY_EVIDENCE"
        column = {"display_group": "resource", "data_role": "FORMAL_OBSERVATION", "applicability_rule": rule}
        assert applies_to(column)
        assert not applies_to({**column, "data_role": "EVIDENCE_REFERENCE"})
        assert not applies_to({**column, "display_group": "production"})

    def test_scoped_original_evidence_projects_with_lineage_and_cannot_override_resource(self):
        edition_sha, capture_sha, proof_sha = "a" * 64, "b" * 64, "c" * 64
        url = file_url("2924-03100012-2A123456")
        quote = "The Atlas Project has no Mineral Resource estimate."
        document = PDFDocument(edition_sha, (quote,), "fixture")
        anchor = bind_native_quote(document, "asx-pdf", 1, quote, ISSUER_NEGATIVE)
        temporal = evaluate_temporal(
            source_sha256=edition_sha, cutoff="2026-11-28", observation_role="DOCUMENT",
            evidence=(TemporalEvidence(edition_sha, "PUBLISHER_EDITION_RECORD", "2026-05-20", url, proof_sha),),
        )
        evidence = _basis({"url": url, "receipt_sha256": capture_sha}, anchor, temporal.to_dict(), "Atlas Project",
                          ISSUER_NEGATIVE, "2026-05-20", publisher_record_sha256=proof_sha)
        evidence.update(policy_sha256="d" * 64, source_manifest_sha256="e" * 64,
                        cutoff="2026-11-28", window_start="2025-11-29")
        policy = load_projection_policy(load_census_columns(CONFIG / "census_columns_v1.json"))
        definition = next(row for row in policy.rows if row["column_id"] == "ore_mt")
        metadata = CensusMetadata(policy, "f" * 64, "1" * 64, {}, {}, applicability={"AU-fixture": evidence})
        unknown = {"project_id": "AU-fixture", "column": definition["display_name"], "value_state": "UNKNOWN",
                   "reason": "NO_ACCEPTED_OBSERVATION"}
        projected = _enrich_cell(dict(unknown), definition, metadata, False)
        self.assertEqual(projected["value_state"], "NOT_APPLICABLE")
        validate_projected_cell(projected, definition)
        _check_applicability_evidence(definition, _evidence(projected), {"cutoff": "2026-11-28"})
        self.assertEqual(_enrich_cell(dict(unknown), definition, metadata, True)["value_state"], "UNKNOWN")
        conflict = {**unknown, "reason": "CONFLICTING_SELECTED_CONTEXT"}
        self.assertEqual(_enrich_cell(conflict, definition, metadata, False)["reason"], "CONFLICTING_SELECTED_CONTEXT")
