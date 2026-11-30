"""Exact legal name matches, live tenure clock and Census listing proof projection."""

from datetime import date
import json
from types import SimpleNamespace
import unittest
from zoneinfo import ZoneInfo

from au_ree_v3.contracts import ContractViolation
from au_ree_v3.exchange_listing import ASXDirectory
from au_ree_v3.holder_issuer_chain import (
    AMBIGUOUS, DIRECT, NO_CURRENT_TITLE, UNBOUND, holder_listing_cells, matches_holder_listing, resolve_holder_issuer,
)
from au_ree_v3.project_attributes import validate_attribute_cell


class CaptureClock:
    def __init__(self, acquired_at="2026-11-30T05:00:00+00:00"):
        self.acquired_at = acquired_at

    def read(self, digest):
        assert digest == "c" * 64
        return json.dumps({"acquired_at": self.acquired_at}).encode()


def _project(*titles):
    return {"project_id": "example-project", "project_name": "Example REE Project", "cutoff": "2026-11-30",
            "issuer": {"listing_status": "UNKNOWN", "reason": "UNVERIFIED", "ticker": None},
            "registered_holders": list(titles)}


def _title(name="Proof Resources Ltd", status="Current", title="EL4000", *, share=None):
    return {
        "legal_name": name, "status": "VERIFIED", "tenement_id": title, "title_status": status,
        "registered_government_holder": True, "interest_pct": share,
        "temporal_decision": {"status": "ELIGIBLE", "source_sha256": "a"*64, "decision_id": "d"*64,
                              "matching_evidence_ids": ["e"*64], "policy_version": "temporal-evidence-v1"},
        "evidence": {
            "source_sha256": "a"*64, "source_capture_sha256": "c"*64, "source_url": "https://example.gov.au/title",
            "kind": "EXACT_GOVERNMENT_TEST_REGISTER", "effective_on": "2026-11-30", "locator": {"title": title},
            "edition_basis": "CAPTURE_AS_EDITION",
            "project_link": {"locator": "PDF page 2, lines 1–2", "source_sha256": "f"*64,
                             "source_url": "https://example.com/scope.pdf"},
        },
    }


def _directory(**rows):
    return ASXDirectory({"exchange": "ASX", "edition_date": "2026-11-30", "source_sha256": "1"*64,
                         "source_capture_sha256": "2"*64, "source_url": "https://www.asx.com.au/companies.csv",
                         "temporal_decision": {"status": "ELIGIBLE"}},
                        {code: {"legal_name": name, "csv_row": index + 4, "quote": f"{name},{code}"}
                         for index, (code, name) in enumerate(rows.items())})


def _resolve(row, directory, content=None):
    settings = SimpleNamespace(research_cutoff=date(2026, 11, 30), timezone=ZoneInfo("Asia/Taipei"))
    return resolve_holder_issuer(row, [], directory, {}, set(), content or CaptureClock(), None, settings)


class HolderIssuerTests(unittest.TestCase):
    def test_exact_legal_name_creates_two_display_fields_with_both_source_roles(self):
        row = _project(_title(share="40"))
        issuer, links, _ = _resolve(row, _directory(PRF="PROOF RESOURCES LIMITED"))
        self.assertEqual(issuer["reason"], DIRECT)
        self.assertEqual(links[0]["registered_title"]["interest_pct"], "40")
        row["issuer"] = issuer
        cells = holder_listing_cells([row], "3"*64, "4"*64)
        self.assertEqual({key[1]: value["value"] for key, value in cells.items()}, {"asx_code": "PRF", "unlisted_company": "否"})
        for (project, column), cell in cells.items():
            payload = {**cell, "project_id": project, "column_id": column}
            validate_attribute_cell(payload)
            self.assertEqual(cell["source_sha256"], "a"*64)
            fields = json.loads(cell["metadata_evidence"])
            self.assertEqual(fields["issuer_asx_directory_source_sha256"], "1"*64)
            self.assertEqual(fields["research_method_flag"], "CAPTURE_AS_EDITION")
            with self.assertRaises(ContractViolation):
                validate_attribute_cell({**payload, "value": "BAD"})
        self.assertFalse(matches_holder_listing("ASX_CODE", "asx_code", "WRG", row["project_name"], fields))

    def test_similar_name_unavailable_is_not_private_or_delisted(self):
        issuer, links, reason = _resolve(_project(_title("Proofed Resources Ltd")), _directory(PRF="PROOF RESOURCES LIMITED"))
        self.assertEqual((issuer["listing_status"], links, reason), ("UNKNOWN", [], UNBOUND))

    def test_historical_only_capture_and_pending_application_are_not_current_titles(self):
        directory = _directory(PRF="PROOF RESOURCES LIMITED")
        same_name_old = _resolve(_project(_title()), directory, CaptureClock("2026-11-29T05:00:00+00:00"))
        pending = _resolve(_project(_title(status="Application")), directory)
        self.assertEqual(same_name_old[2], NO_CURRENT_TITLE)
        self.assertEqual(pending[2], NO_CURRENT_TITLE)

    def test_two_listing_parties_hold_singleton_projection_and_keep_reported_jv_shares(self):
        row = _project(_title(share="40"), _title("Joint Minerals Limited", share="60"))
        issuer, links, reason = _resolve(row, _directory(PRF="PROOF RESOURCES LIMITED", JVX="JOINT MINERALS LIMITED"))
        self.assertEqual(reason, AMBIGUOUS)
        self.assertEqual(issuer["listing_status"], "UNKNOWN")
        self.assertEqual([link["registered_title"]["interest_pct"] for link in links], ["40", "60"])

    def test_multiple_exact_directory_entries_do_not_assume_unique_code(self):
        _, links, reason = _resolve(_project(_title()), _directory(PRF="PROOF RESOURCES LIMITED", PRT="PROOF RESOURCES LTD"))
        self.assertEqual((links, reason), ([], UNBOUND))
