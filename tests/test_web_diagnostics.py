"""Check optional candidate diagnostic projections and immutable release joins."""

import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from au_ree_v3.web_diagnostics import DIAGNOSTIC_SCHEMA, WebDiagnosticError, candidate_diagnostics, verify_diagnostics


class WebDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.release = "a" * 64
        self.projects = [{"id": "AU-source", "cells": [
            {"lineage_id": "AU-source:0", "state": "UNKNOWN"},
            {"lineage_id": "AU-source:1", "state": "PRESENT"},
        ]}]
        self.columns = [{"column_id": "grade"}, {"column_id": "ore"}]
        self.codes = {"final_reason": "NO_SELECTED_MRE", "blocking_gate": "RESOURCE_CUTOFF",
                      "blocking_reason": "CUTOFF_CONFLICT"}

    def test_sidecar_projects_only_allowlisted_codes_and_maps_canonical_column(self):
        with TemporaryDirectory() as directory:
            ledger = Path(directory) / "diagnostics.json.gz"
            ledger.write_bytes(gzip.compress(json.dumps({"after_release": self.release, "cells": [
                {"project_id": "AU-source", "column_id": "grade", **self.codes,
                 "blocking_evidence": {"path": "/private/source", "quote": "Source text"}},
                {"project_id": "AU-source", "column_id": "ore", "final_reason": "CENSUS_VALUE_PRESENT",
                 "blocking_gate": "", "blocking_reason": ""},
            ]}).encode()))
            document = candidate_diagnostics(ledger, self.release, self.columns, self.projects)
            self.assertEqual(document, {"schema_version": DIAGNOSTIC_SCHEMA, "release_id": self.release, "cells": {
                "AU-source:0": self.codes,
                "AU-source:1": {"final_reason": "CENSUS_VALUE_PRESENT", "blocking_gate": None, "blocking_reason": None},
            }})
            with self.assertRaisesRegex(WebDiagnosticError, "another release"):
                candidate_diagnostics(ledger, "b" * 64, self.columns, self.projects)

    def test_incomplete_pairs_present_cell_and_unknown_cells_are_rejected(self):
        for key, codes in (("AU-source:0", {**self.codes, "blocking_reason": None}),
                           ("AU-source:1", self.codes), ("unknown:0", self.codes),
                           ("AU-source:0", {**self.codes, "blocking_gate": "EVIDENCE_UNBOUND"}),
                           ("AU-source:0", {**self.codes, "blocking_gate": "unparsed notes"})):
            with self.subTest(key=key, codes=codes), self.assertRaises(WebDiagnosticError):
                verify_diagnostics({"schema_version": DIAGNOSTIC_SCHEMA, "release_id": self.release,
                                    "cells": {key: codes}}, self.release, self.projects)
