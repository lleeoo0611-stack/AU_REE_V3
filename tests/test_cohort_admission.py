"""Independent expectations for historical cohort triage, not a selection authority."""

import json
from pathlib import Path
from unittest import TestCase

from au_ree_v3.cohort_admission import _best, _check, _marker_anchors, _marker_groups, _purpose, _route_state, _text_checks
from au_ree_v3.cohort_reread import _scan
from au_ree_v3.documents import DocumentCache, PDFDocument
from tools.census_v2_coverage_diagnostic import (
    _gap_cases, _gap_formula_result, _gap_typed_result, _independent_reread, _pending_work, _purpose_status,
    _typed_rule_failure, hash_bytes, historical_value_comparison, purpose_followup_input,
    purpose_gap_input, residual_category, work_ledger_input,
)


class CohortAdmissionTest(TestCase):
    def setUp(self):
        self.original = "a" * 64
        self.locator = "PDF page 3, line 5, columns 30-32"
        self.empty = {"selection_id": "", "locator": "", "value_origin": "", "source_sha256": "",
                      "value_state": "UNKNOWN"}
        self.numeric = "NUMERIC", self.original, [self.locator], "candidate", {
            "ORIGINAL": _check("PASS", "EXACT_ORIGINAL_TOKEN_ANCHOR"),
            "JORC_CATEGORY": _check("FAIL", "INFERRED_ONLY_OUTSIDE_ADMISSION"),
        }

    def test_resolving_display_does_not_mark_resource_formally_selected(self):
        display = {"source_sha256": self.original, "locator": self.locator}
        result = _route_state(self.numeric, self.empty, display)
        self.assertEqual(result["display"]["status"], "PRESENT")
        self.assertEqual(result["formal"]["first_open_gate"], "JORC_CATEGORY")
        self.assertEqual(result["formal"]["status"], "FAIL")

    def test_matching_project_and_value_without_exact_locator_is_insufficient(self):
        different_locator = "PDF page 3, line 8, columns 30-32"
        archived = {**self.empty, "locator": different_locator, "selection_id": "selection",
                    "source_sha256": self.original, "value_origin": "FORMAL_SELECTION", "value_state": "PRESENT"}
        display = {"source_sha256": self.original, "locator": different_locator}
        result = _route_state(self.numeric, archived, display)
        self.assertIsNone(result["selection_id"])
        self.assertNotEqual(result["display"]["status"], "PRESENT")

    def test_considers_best_path_and_preserves_failed_alternatives(self):
        unavailable = _purpose({"CUTOFF": _check("BLOCKED", "NO_EDITION_PROOF")}, "PASS")
        conflicted = _purpose({"SCOPE": _check("FAIL", "SCOPE_CONFLICT")}, "PASS")
        not_run = _purpose({"CUTOFF": _check("NOT_RUN", "NOT_TESTED")}, "PASS")
        self.assertEqual(_best([{"formal": row} for row in (unavailable, conflicted)], "formal"), conflicted)
        self.assertEqual(not_run["status"], "NOT_RUN")

    def test_verified_same_edition_moves_text_to_typed_role_check(self):
        text = {"temporal_decision": {
            "status": "ELIGIBLE", "reason": "EXACT_EDITION_PUBLIC_BY_CUTOFF",
            "decision_id": "temporal", "policy_version": "temporal-evidence-v1",
        }}
        self.assertEqual(_purpose(_text_checks(text), "PASS")["first_open_gate"], "COLUMN_ROLE")
        text["temporal_decision"]["status"] = "INELIGIBLE"
        self.assertEqual(_purpose(_text_checks(text), "PASS")["status"], "FAIL")

    def test_no_structured_route_reports_original_check_unexecuted(self):
        result = _best([], "display")
        self.assertEqual((result["status"], result["first_open_gate"]), ("NOT_RUN", "ORIGINAL"))

    def test_archived_markers_require_source_and_physical_page(self):
        key = ("AU-01", "礦石蘊藏量_Mt")
        row = {"v2_source_sha256": [self.original], "v2_page": "2", "v2_markers": ["Total 10 Mt", "TREO grade"]}
        group = _marker_groups({key: row})
        self.assertEqual(group[self.original], [(key, 2, row["v2_markers"])])
        self.assertFalse(_marker_groups({key: {**row, "v2_source_sha256": [self.original, "b" * 64]}}))

    def test_archived_compound_locator_checks_each_document_at_explicit_page(self):
        key = ("AU-01", "NdPr蘊藏量_kt_需兩者皆公布")
        other = "b" * 64
        relation = {"documents": {
            "estimate": {"sha256": self.original, "pages": [{"page": 2, "markers": ["resource estimate"]}]},
            "assay": {"sha256": other, "pages": [{"page": 5, "markers": ["assay basis"]}]},
            "unrelated": {"sha256": "c" * 64, "pages": [{"page": 8, "markers": ["unrelated"]}]},
        }}
        row = {"v2_source_sha256": [self.original, other], "v2_page": "9",
               "v2_markers": ["not a document-specific marker"], "v2_locator": json.dumps(relation)}
        grouped = _marker_groups({key: row})
        self.assertEqual(grouped, {self.original: [(key, 2, ["resource estimate"])],
                                   other: [(key, 5, ["assay basis"])]})

    def test_exact_page_quote_rebinding_never_uses_a_number_on_another_page(self):
        pages = ("Measured 2 Mt, TREO grade", "Total 10 Mt at 840 ppm TREO grade")
        document = PDFDocument(self.original, pages, "fixture")
        bad, result = _marker_anchors(document, self.original, 1, ["Total 10 Mt", "TREO grade"])
        self.assertFalse(bad)
        self.assertEqual(result["reason"], "ARCHIVED_MARKER_MISMATCH_ON_EXACT_NATIVE_PAGE")
        anchors, result = _marker_anchors(document, self.original, 2, ["Total 10 Mt", "TREO grade"])
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(len(anchors), 2)
        self.assertTrue(all(anchor.startswith("PDF page 2,") for anchor in anchors))

    def test_display_value_match_needs_typed_basis_and_original_edition(self):
        historical = {"value": "0.084", "source_sha256": self.original, "effective_date": "2022-11-28"}
        cell = {"value_state": "UNKNOWN", "column_id": "treo_grade_pct"}
        valid = {"data_role": "REPORTED_RESOURCE", "source_sha256": self.original,
                 "raw_token": "840", "raw_unit": "ppm", "context": {"chemical_basis": "TREO"}}
        key = ("AU-01", "TREO品位_pct")
        self.assertEqual(historical_value_comparison(key, historical, cell, {"reported": [valid]}), "VALUE_MATCH")
        for report in ({**valid, "context": {"chemical_basis": "TREO-Ce"}},
                       {**valid, "source_sha256": "b" * 64}):
            self.assertEqual(historical_value_comparison(key, historical, cell, {"reported": [report]}),
                             "REFERENCE_OR_FORMAT_DIFFERENCE")

    def test_missing_edition_keeps_available_bytes_and_temporal_qualification_separate(self):
        self.assertEqual(residual_category([]), 2)
        unavailable = {"readback": "EXACT_BYTES_UNAVAILABLE", "acquisition_status": "DIFFERENT_EDITION"}
        self.assertEqual(residual_category([unavailable]), 1)
        recovered = {**unavailable, "acquisition_status": "EXACT_TEMPORAL_UNPROVEN"}
        self.assertEqual(residual_category([unavailable, recovered]), 3)

    def test_qualification_failure_requires_an_exact_typed_and_scoped_route(self):
        checks = {gate: _check("PASS", "VERIFIED") for gate in ("ORIGINAL", "COLUMN_ROLE", "SCOPE")}
        checks["CHEMICAL_BASIS"] = _check("FAIL", "INCOMPATIBLE_CHEMISTRY")
        self.assertEqual(list(_typed_rule_failure([{"formal": {"checks": checks}}])),
                         [("CHEMICAL_BASIS", "INCOMPATIBLE_CHEMISTRY")])
        checks["COLUMN_ROLE"] = _check("NOT_RUN", "NECESSARY_TYPED_READ_OUTSTANDING")
        self.assertEqual(list(_typed_rule_failure([{"formal": {"checks": checks}}])), [])

    def test_read_signal_alone_does_not_execute_purpose_gate(self):
        row = {"family": "stage", "prior_category": "3"}
        archived = {"v2_source_sha256": [self.original]}
        audit = {"display": {"first_open_gate": "COLUMN_ROLE"}, "routes": []}
        evidence = {"native_reread": [{"source_sha256": self.original, "read_status": "PASS",
                                      "scoped_lexical_signals": 2, "native_role_cells": 0}],
                    "purpose_review_cases": [], "projection_result": {"reason": "NO_APPROVED_SELECTION"}}
        self.assertEqual(_pending_work(row, archived, audit, evidence)[:2], ("3b", "NOT_RUN"))
        check = {"check": "TYPED_ATTRIBUTE_PURPOSE", "status": "BLOCKED", "reason": "SCOPED_ASSERTION_UNBOUND"}
        independent = {"attempted_checks": [check], "replay_exact_overlap": ["b" * 64]}
        evidence["independent_original_checks"] = [independent]
        self.assertEqual(_pending_work(row, archived, audit, evidence)[:2], ("3b", "NOT_RUN"))
        independent["replay_exact_overlap"].append(self.original)
        self.assertEqual(_pending_work(row, archived, audit, evidence)[:2], ("3c", "BLOCKED"))
        check["status"] = "NOT_RUN"
        self.assertEqual(_pending_work(row, archived, audit, evidence)[:2], ("3b", "NOT_RUN"))
        evidence["purpose_review_cases"].append({"reason": "HISTORICAL_OBSERVATION_DATE_MISSING"})
        self.assertEqual(_pending_work(row, archived, audit, evidence)[:2], ("3c", "BLOCKED"))

    def test_manifestless_archived_json_is_parsed_and_wrong_edition_remains_blocked(self):
        original = b'{"features":[{"type":"Feature"}]}'
        digest = hash_bytes(original)
        read = _scan(digest, (), (), lambda _: original, DocumentCache(), None)
        self.assertEqual((read["kind"], read["rows"], read["status"]), ("json", 1, "PASS"))
        wrong = _scan(self.original, (), (), lambda _: original, DocumentCache(), None)
        self.assertEqual((wrong["reason"], wrong["status"]), ("EXACT_SOURCE_SHA256_MISMATCH", "BLOCKED"))

    def test_independent_lane_overlaps_only_replay_verified_source_editions(self):
        other = "b" * 64
        row = {"checked_original_sha256": [self.original, other], "status": "NOT_RUN"}
        target = ({"source_sha256": self.original, "read_status": "PASS"}, {"source_sha256": other, "read_status": "BLOCKED"})
        overlap, = _independent_reread((row,), target)
        self.assertEqual(overlap["replay_exact_overlap"], [self.original])
        self.assertEqual(overlap["status"], "NOT_RUN")

    def test_frozen_work_ledger_retains_every_residual_key_and_actual_prior_status(self):
        directory = Path(__file__).resolve().parents[1] / "docs/research"
        cohort, initial = work_ledger_input(directory)
        keys = lambda rows: {(row["project_id"], row["column_id"]) for row in rows}
        self.assertEqual(len(keys(initial)), 1180)
        self.assertEqual(keys(initial), keys(cohort["cells"]))
        self.assertEqual(sum(row["prior_execution_status"] == "NOT_RUN" for row in initial), 266)

    def test_purpose_followup_preserves_distinct_and_overlapping_frozen_scopes(self):
        directory = Path(__file__).resolve().parents[1] / "docs/research"
        rows, evidence, _, pending, decision, _ = purpose_followup_input(directory)
        self.assertEqual((len(rows), len(evidence), len(pending), len(decision)), (1180, 1180, 175, 30))
        self.assertEqual((len(pending.intersection(decision)), len(pending | decision.keys())), (7, 198))

    def test_purpose_gap_review_keeps_181_typed_keys_separate_from_formula_dependencies(self):
        directory = Path(__file__).resolve().parents[1] / "docs/research"
        rows, evidence, _, gaps, _ = purpose_gap_input(directory)
        self.assertEqual((len(rows), len(evidence), len(gaps)), (1180, 1180, 660))
        self.assertEqual(sum(rows[key]["family"] != "formula" for key in gaps), 181)

    def test_purpose_gap_native_read_needs_a_typed_reason(self):
        reads = [{"read_status": "PASS", "scoped_lexical_signals": 2}]
        self.assertEqual(_gap_typed_result("geography", [], reads)[1], "NOT_RUN")
        cases = [{"reason": "NO_VERIFIED_PROJECT_TENEMENT_LIST"},
                 {"reason": "SINGLE_DEPOSIT_POINT_DOES_NOT_COVER_FIXED_COMBINED_SCOPE"}]
        self.assertEqual(_gap_typed_result("geography", cases, reads),
                         ("3c", "BLOCKED", "LOCATION_PURPOSE", cases[1]["reason"]))
        verified = {"verdict": "VALIDATED", "reason": "MILESTONE_BY_PUBLICATION"}
        self.assertEqual(_gap_typed_result("stage", [verified], reads)[1], "NOT_RUN")
        verified["selection_blocker"] = "CONFLICTING_TYPED_MILESTONE_ELIGIBILITY"
        self.assertEqual(_gap_typed_result("stage", [verified], reads)[-1], verified["selection_blocker"])

    def test_purpose_gap_formula_reports_missing_matching_operands_separately(self):
        key = ("AU-01", "ceo2_kt")
        method = {"v2_method": "ORE_MT_X_OXIDE_PPM_X_0_001", "column_id": key[1]}
        result, detail = _gap_formula_result(key, method, {"reason": "NO_APPROVED_SELECTION"}, [],
                                             [{"variable": "grade", "observation_id": "grade-input"}])
        self.assertEqual(result[:3], ("3c", "BLOCKED", "FORMULA_INPUTS"))
        route, = detail["registered_formula_routes"]
        self.assertEqual(route["required_roles_not_in_selected_observations"], ["ceo2_ppm", "ore_mt"])

    def test_purpose_gap_keeps_concrete_issuer_blocker_before_holder_summary(self):
        key = ("AU-01", "unlisted_company")
        native = {"reason": "CURRENT_PROJECT_SCOPE_NOT_ATTESTED", "status": "BLOCKED"}
        holders = {"AU-01": {"issuer": {"reason": "EXACT_PROJECT_ISSUER_AND_EXCHANGE_STATUS_AT_CUTOFF_NOT_ATTESTED"}}}
        cases, _ = _gap_cases({key: {"purpose_review_cases": []}}, key, "issuer",
                              {key: [native], ("AU-01", "issuer"): []}, holders)
        self.assertEqual(_gap_typed_result("issuer", cases, [{"read_status": "PASS"}])[-1], native["reason"])
        self.assertEqual(cases[1]["holder_review"], holders["AU-01"])

    def test_purpose_followup_needs_concrete_executed_review_and_verified_alternatives(self):
        row = {"work_class": "3b", "execution_status": "NOT_RUN", "first_open_gate": "ORIGINAL", "reason": "OLD"}
        missing_alternative = "b" * 64
        original = {"source_sha256": self.original, "read_status": "PASS", "scoped_lexical_signals": 1, "native_role_cells": 0}
        alternative = {**original, "source_sha256": missing_alternative}
        blocker = {"check": "SCOPE", "status": "BLOCKED", "reason": "other project", "method": "selector-v1",
                   "quote": "Named subject is a neighboring deposit", "source_sha256": self.original}
        lane = {"status": "BLOCKED", "checked_original_sha256": [self.original], "attempted_checks": [blocker]}
        checked = {self.original: "PASS"}
        self.assertEqual(_purpose_status(row, [original], [lane], checked, True, None, None),
                         ("3c", "BLOCKED", "SCOPE", "other project"))
        self.assertEqual(_purpose_status(row, [original, alternative], [lane], checked, True, None, None)[:2],
                         ("3b", "NOT_RUN"))
        lane["checked_original_sha256"].append(missing_alternative)
        checked[missing_alternative] = "PASS"
        self.assertEqual(_purpose_status(row, [original, alternative], [lane], checked, True, None, None)[:2],
                         ("3b", "NOT_RUN"))
        blocker["source_sha256s"] = [self.original, missing_alternative]
        self.assertEqual(_purpose_status(row, [original, alternative], [lane], checked, True, None, None)[:2],
                         ("3c", "BLOCKED"))
        blocker.pop("quote")
        self.assertEqual(_purpose_status(row, [original], [lane], checked, True, None, None)[:2], ("3b", "NOT_RUN"))

    def test_purpose_followup_keeps_temporal_success_and_typed_rejection_separate(self):
        row = {"work_class": "3b", "execution_status": "NOT_RUN", "first_open_gate": "CUTOFF", "reason": "OLD"}
        result = {"check": "CUTOFF", "status": "PASS", "reason": "qualified archival evidence", "method": "temporal-gate",
                  "evidence": {"source_sha256": self.original, "locator": self.locator}}
        lane = {"status": "PASS", "checked_original_sha256": [self.original], "attempted_checks": [result]}
        checked = {self.original: "PASS"}
        self.assertEqual(_purpose_status(row, (), [{**lane, "receipt_purpose": "TEMPORAL"}], checked, True, None, None),
                         ("3b", "NOT_RUN", "CUTOFF", "OLD"))
        result.update(check="CHEMICAL_BASIS", status="FAIL", reason="unapproved chemistry")
        lane["status"] = "FAIL"
        self.assertEqual(_purpose_status(row, (), [lane], checked, True, None, None)[:2], ("3b", "NOT_RUN"))
        result["typed_observation"] = {"printed_grade": "0.22% REO", "locator": self.locator}
        self.assertEqual(_purpose_status(row, (), [lane], checked, True, None, None),
                         ("3a", "FAIL", "CHEMICAL_BASIS", "unapproved chemistry"))
