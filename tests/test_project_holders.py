"""Holder proof contracts and purpose separation."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo
from datetime import date

from au_ree_v3.contracts import ContractViolation
from au_ree_v3.issuer_gap_classification import _purpose_gap_class
from au_ree_v3.project_holders import (
    _binding_rows, _checked_ownership, _checked_scope, _current_issuer, _selected_holders, _tag_registered,
    project_holders_csv,
)
from au_ree_v3.registry import Project, ProjectRegistry


def _anchor(text, *, start=30, page=1):
    return SimpleNamespace(quote=text, page=page, text_span={"start": start, "end": start + len(text)})


class ProjectHolderTests(TestCase):
    def test_exact_legal_holder_role_and_share_cannot_be_inferred_from_parent_name(self):
        anchors = {"row": _anchor("E63/1496 at Newmont is 90% held by Local Gold Pty Ltd, a subsidiary of Parent Ltd.")}
        local = {"legal_name": "Local Gold Pty Ltd", "tenement_id": "E 63/1496", "interest_pct": "90"}
        self.assertTrue(_checked_ownership(local, anchors))
        self.assertFalse(_checked_ownership({**local, "legal_name": "Parent Ltd"}, anchors))
        self.assertFalse(_checked_ownership({**local, "interest_pct": "100"}, anchors))
        evidence = {"row": _anchor("E63/1496 is proposed to be 90% held by Local Gold Pty Ltd.")}
        self.assertFalse(_checked_ownership(local, evidence))

    def test_holder_entity_is_not_a_project_scope(self):
        holder = {"legal_name": "Newmont Gold Pty Ltd", "tenement_id": "E 63/1496"}
        project = Project("AU-" + "0" * 20, "Newmont", "WA", None, None, ())
        claim = {"row": _anchor("E63/1496 is 90% held by Newmont Gold Pty Ltd")}
        self.assertFalse(_checked_scope(project, holder, claim))
        claim["scope"] = _anchor("E63/1496 including the Newmont deposit")
        self.assertTrue(_checked_scope(project, holder, claim))

    def test_native_schedules_bind_holder_and_preserve_missing_or_explicit_percent(self):
        holder = {"legal_name": "VHM Ltd", "tenement_id": "EL 6419", "interest_pct": None}
        anchors = {
            "row": _anchor("EL 6419 NW Victoria VHM Ltd Cannie Current 443 18/05/2018 17/05/2028", start=100),
            "table_header": _anchor("Licence Location Holder Project Status Area (km²) Granted Expires", start=0),
        }
        self.assertTrue(_checked_ownership(holder, anchors))
        self.assertFalse(_checked_ownership({**holder, "interest_pct": "100"}, anchors))
        self.assertFalse(_checked_ownership(holder, {"row": anchors["row"]}))
        owner = {"legal_name": "Kalkaroo Copper Pty Ltd", "tenement_id": "EL 1234", "interest_pct": "100",
                 "native_legal_alias": "Kalkaroo"}
        anchors = {
            "row": _anchor("EL 1234 Kalkaroo 100 Current", start=70),
            "table_header": _anchor("Tenement Registered Owner¹ % Interest Status", start=0),
            "legal_name": _anchor("Kalkaroo: Kalkaroo Copper Pty Ltd, a wholly owned subsidiary of Havilah Resources Limited"),
        }
        self.assertTrue(_checked_ownership(owner, anchors))
        self.assertFalse(_checked_ownership({**owner, "legal_name": "Havilah Resources Limited"}, anchors))

    def test_unknown_exchange_is_not_governed_by_legal_form_or_ticker_lead(self):
        project = Project("AU-" + "0" * 20, "Newmont", "WA", "Pty Ltd", "GOLD", ())
        proposed = {"legal_name": "Pty Ltd", "listing_status": "UNLISTED_PRIVATE", "reason": "TITLE_HOLDER_ONLY"}
        with patch("au_ree_v3.project_holders._attributable_entity_cell", return_value=None):
            reviewed = _current_issuer(project, proposed, {})
        self.assertIsNone(reviewed["legal_name"])
        self.assertEqual(reviewed["listing_status"], "UNKNOWN")
        self.assertIsNone(reviewed["ticker"])

    def test_sources_from_distinct_roles_and_dates_are_retained_without_substitution(self):
        issuer = {"legal_name": "Local Gold Pty Ltd", "tenement_id": "E63/1496", "interest_pct": "100",
                  "status": "VERIFIED", "evidence": {"effective_on": "2026-11-25", "source_sha256": "1" * 64}}
        government = {"native_holder_text": "OTHER PTY LTD", "tenement_id": "E 63/1496",
                      "evidence": {"effective_on": "2026-09-11"}}
        selected, conflicts = _selected_holders([issuer])
        row = {"holders": selected, "holder_conflicts": conflicts}
        _tag_registered(row, [government], "GOVERNMENT_TITLE_HOLDER_AT_DATASET_EDITION")
        self.assertEqual(row["holders"], [issuer])
        self.assertIs(row["registered_holders"][0], government)
        self.assertEqual(row["holder_conflicts"][0]["reason"], "DIFFERENT_TITLE_ROLE_OR_EVIDENCE_DATE")

    def test_fixed_cohort_requires_every_id_and_diagnostic_reason(self):
        project = Project("AU-" + "0" * 20, "Newmont", "WA", None, None, ())
        registry = ProjectRegistry((project,), "1" * 64)
        settings = SimpleNamespace(research_cutoff=date(2026, 11, 28), timezone=ZoneInfo("Asia/Taipei"))
        row = {"project_id": project.project_id, "project_name": project.name, "holders": [],
               "holder_gap": "NO_EXACT_PROJECT_TITLE_LINK", "issuer": {
                   "listing_status": "UNKNOWN", "reason": "NO_OFFICIAL_EXCHANGE_EVIDENCE",
               }}
        spec = {"schema": "project-holders-v1", "cutoff": "2026-11-28", "timezone": "Asia/Taipei", "projects": [row]}
        with TemporaryDirectory() as temporary:
            pin = Path(temporary) / "holders.json"
            pin.write_text(json.dumps(spec))
            self.assertEqual(_binding_rows(pin, settings, registry), ({project.project_id: row},
                                                                      sha256(pin.read_bytes()).hexdigest()))
            pin.write_text(json.dumps({**spec, "projects": []}))
            with self.assertRaises(ContractViolation):
                _binding_rows(pin, settings, registry)
        csv = project_holders_csv([row])
        self.assertIn(b"NO_OFFICIAL_EXCHANGE_EVIDENCE", csv)

    def test_index_coverage_gap_does_not_create_private_status_or_no_disclosure(self):
        baseline = {"lifecycle_status": "NO_GOVERNED_LIFECYCLE_EVIDENCE", "primary_gap": "SOURCE_REQUEST_ERROR",
                    "scope_gap": "MENTION_WITHOUT_EXACT_SCOPE", "index_coverage": "COVERAGE_NOT_ATTESTED_FOR_ABSENCE"}
        holder = {"issuer": {"listing_status": "UNKNOWN"}}
        self.assertEqual(_purpose_gap_class(baseline, holder)[0], "C")
        self.assertEqual(_purpose_gap_class({**baseline, "primary_gap": "SOURCE_ACCESS_RESTRICTED"}, holder)[0], "D")
