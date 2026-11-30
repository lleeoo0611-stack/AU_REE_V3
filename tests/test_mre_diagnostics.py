import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from au_ree_v3.mre_diagnostics import diagnosis_totals, save_diagnosis, verify_diagnoses


PROJECT = "AU-" + "c" * 20
DIGEST = "f" * 64
QUOTE = "Table 1. Inferred Mineral Resource 1.0 Mt"


def fixture():
    witness = {"source_sha256": DIGEST, "physical_page": 1, "quote": QUOTE}
    review = {
        "project_id": PROJECT, "project_name": "Test Project",
        "candidate": {"source_sha256": DIGEST, "physical_page": 1,
                      "estimate_name": "Inferred Mineral Resource", "publication_date": None},
        "witnesses": [witness], "passed_gates": ["ORIGINAL"], "potential_unlock_cells": 1,
        "first": {"gate": "RESOURCE_CUTOFF", "reason": "CUTOFF_CONFLICT", "category": "RULE_LIMIT",
                  "decision_or_policy": "25", "detail": "The threshold is ambiguous."},
        "next": {"gate": "CHEMICAL_BASIS", "reason": "CHEMICAL_BASIS_UNBOUND", "detail": "The species are absent."},
    }
    ledger = {"cells": [{"project_id": PROJECT, "column_id": "ore_mt", "after": {"reason": "NO_SELECTED_MRE"}}]}
    manifest = {"editions": [{"sha256": DIGEST, "project_ids": [PROJECT], "receipt_sha256": "receipt",
                              "temporal_decision": {"status": "ELIGIBLE"}}]}
    return review, ledger, manifest


class MREDiagnosticsTest(TestCase):
    @patch("au_ree_v3.mre_diagnostics.DocumentCache")
    def test_round_trip_records_witness_and_second_gate(self, cache):
        cache.return_value.pdf.return_value = SimpleNamespace(pages=(QUOTE.replace(" ", "  "),))
        review, ledger, manifest = fixture()
        store = SimpleNamespace(read=lambda digest: b"retained source")
        checked = list(verify_diagnoses([review], ledger, manifest, store))
        self.assertEqual(diagnosis_totals(checked)["cases_by_category"], {"RULE_LIMIT": 1})
        with TemporaryDirectory() as directory:
            path = Path(directory) / "diagnosis.csv"
            save_diagnosis(path, checked)
            with path.open() as file:
                row = next(csv.DictReader(file))
        self.assertEqual(row["next_reason"], "CHEMICAL_BASIS_UNBOUND")
        self.assertEqual(json.loads(row["witnesses"])[0]["eligible_capture_refs"], ["receipt"])
        self.assertIn({"gate": "RESOURCE_CUTOFF", "status": "FIRST_BLOCKER"}, json.loads(row["gate_trace"]))

    @patch("au_ree_v3.mre_diagnostics.DocumentCache")
    def test_rejects_misquoted_or_dropped_scope(self, cache):
        cache.return_value.pdf.return_value = SimpleNamespace(pages=("A different printed row",))
        review, ledger, manifest = fixture()
        store = SimpleNamespace(read=lambda digest: b"retained source")
        with self.assertRaisesRegex(ValueError, "does not match"):
            list(verify_diagnoses([review], ledger, manifest, store))
        with self.assertRaisesRegex(ValueError, "exactly once"):
            list(verify_diagnoses([], ledger, manifest, store))
