"""Exercise exact route joins and the separate historical/supplemental denominators."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from au_ree_v3.cohort_admission import _matched_forecast, _route_state
from au_ree_v3.cohort_evidence import compare_funnels, numeric_evidence, route_evidence


def result(gate=None, reason="PASS"):
    return {"first_open_gate": gate, "reason": reason, "status": "BLOCKED" if gate else "PASS"}


def audit_row(project, historical, formal):
    return {
        "project_id": project, "column_id": "ore_mt", "historical_candidate_cell": historical,
        "display": result(), "formal": formal, "mcda": result(),
    }


class CohortEvidenceTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "receipt.json")
        self.cells = {("project", "stage"): {"candidate_text_evidence": {"source_sha256": "source"}}}
        self.check = {"status": "PASS", "reason": "EXACT_PROOF"}

    def save(self, record):
        self.path.write_text(json.dumps(record), encoding="utf-8")
        return self.path

    def route_report(self, *cells, recovery="recover", build="build"):
        return {
            "status": "PASS", "schema": "route-v1", "recovery_sha256": recovery, "build_receipt_sha256": build,
            "text": [{"project_id": "project", "column": "stage", "source_sha256": "source", **cell}
                     for cell in cells],
        }

    def attach(self, report):
        return route_evidence((self.save(report),), cells=self.cells, recovery_sha="recover", build_sha="build")

    def test_exact_text_route_requires_correct_recovery_build_and_source(self):
        checks = {"COLUMN_ROLE": self.check}
        attached, pins = self.attach(self.route_report({"checks": checks}))
        self.assertEqual(attached["text", ("project", "stage"), "source"], checks)
        self.assertEqual(len(pins[0]["sha256"]), 64)
        for report in (
            self.route_report({"checks": checks}, recovery="changed"),
            self.route_report({"checks": checks}, build="changed"),
            self.route_report({"checks": checks, "source_sha256": "other"}),
            self.route_report({"checks": checks, "column": "resource"}),
        ):
            with self.assertRaises(ValueError):
                self.attach(report)

    def test_receipt_cannot_inject_selection_or_repeat_target(self):
        with self.assertRaises(ValueError):
            self.attach(self.route_report({"checks": {"SELECTION": self.check}}))
        row = {"checks": {"SCOPE": self.check}}
        with self.assertRaises(ValueError):
            self.attach(self.route_report(row, row))

    def test_numeric_assessment_requires_pinned_database_without_selecting(self):
        report = {"schema": "numeric-v1", "status": "PASS", "database_sha256": "db", "build_receipt_sha256": "build",
                  "cells": [{"project_id": "project", "column": "stage", "reason": "MISSING_FORMULA"}]}
        args = {"cells": self.cells, "recovery_sha": "recover", "database_sha": "db", "build_sha": "build"}
        assessment, _ = numeric_evidence(self.save(report), **args)
        self.assertEqual(assessment["project", "stage"]["reason"], "MISSING_FORMULA")
        with self.assertRaises(ValueError):
            numeric_evidence(self.save({**report, "database_sha256": "different"}), **args)

    def test_same_source_descriptive_selection_counts_only_for_display(self):
        cell = {"value_origin": "VERIFIED_METADATA", "selection_id": "selection", "locator": "full locator",
                "source_sha256": "source", "evidence_state": "VALIDATED_DESCRIPTIVE"}
        checks = {"ORIGINAL": self.check, "COLUMN_ROLE": {**self.check, "selection_id": "selection"}}
        audited = _route_state(("TEXT", "source", ["excerpt"], None, checks), cell, None)
        self.assertEqual(audited["display_selection_id"], "selection")
        self.assertEqual(audited["display"]["status"], "PRESENT")
        self.assertIsNone(audited["selection_id"])
        self.assertEqual(audited["formal"]["reason"], "DESCRIPTIVE_SELECTION_CENSUS_DISPLAY_ONLY")
        changed = _route_state(("TEXT", "other", ["excerpt"], None, checks), cell, None)
        self.assertNotIn("display_selection_id", changed)

    def test_forecast_overlay_must_resolve_the_original_project_column_and_source(self):
        identity = "a" * 64
        found = {"status": "PASS", "reason": "NATIVE_FORECAST_PRODUCT_CONTEXT_REPLAYED"}
        report = self.route_report({"checks": {"COLUMN_ROLE": found}, "forecast_fact_ids": [identity]})
        attached, _ = self.attach(report)
        exact = ("TEXT", "source", ["excerpt"], None, attached["text", ("project", "stage"), "source"])
        key = ("project", "product_output", identity)
        display = {key: {"source_sha256": "source"}}
        self.assertEqual(_matched_forecast(display, "project", "product_output", exact), (identity,))
        self.assertEqual(_matched_forecast(display, "different", "product_output", exact), ())
        self.assertEqual(_matched_forecast(display, "project", "ore_mt", exact), ())
        self.assertEqual(_matched_forecast({key: {"source_sha256": "other"}}, "project", "product_output", exact), ())
        cell = {"value_origin": "", "selection_id": "", "locator": "", "source_sha256": "", "evidence_state": ""}
        audited = _route_state(exact, cell, None, forecast=(identity,))
        self.assertEqual(audited["display"]["status"], "PRESENT")
        self.assertEqual(audited["formal"]["reason"], "VERIFIED_FORECAST_CENSUS_DISPLAY_ONLY")

    def test_before_after_uses_same_fixed_membership_separately(self):
        fields = {"schema": "historic-v1", "status": "PASS", "cutoff": "2026-11-28", "timezone": "Asia/Taipei"}
        historical = audit_row("historical", True, result("CUTOFF", "NO_PROOF"))
        supplemental = audit_row("supplemental", False, result("SCOPE", "NO_SCOPE"))
        old = {**fields, "cells": [supplemental, historical]}
        changed = audit_row("historical", True, result("SCOPE", "NO_SCOPE"))
        after = {**fields, "cells": [changed, supplemental]}
        report = compare_funnels(self.save(old), after)
        self.assertEqual(report["historical"]["cells"], 1)
        self.assertEqual(report["supplemental"]["formal"]["changed"], [])
        self.assertEqual(report["historical"]["formal"]["changed"], [
            {"before": ["CUTOFF", "NO_PROOF"], "after": ["SCOPE", "NO_SCOPE"], "count": 1},
        ])
        with self.assertRaises(ValueError):
            compare_funnels(self.save(old), {**fields, "cells": [audit_row("historical", False, result()), supplemental]})
