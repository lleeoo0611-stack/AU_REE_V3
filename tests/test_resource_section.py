"""Independent arithmetic and abstention controls for display recovery."""

import unittest

from au_ree_v3.census_recovery import reopen_locations
from au_ree_v3.resource_section import indicated_component, wrapped_totals
from au_ree_v3.table_role_corpus import shadow_column


class ResourceSectionTests(unittest.TestCase):
    title = "Table 3: Field Resource Estimate."
    statement = """Table 3: Field Resource Estimate.
RESOURCE Mass Weighted Contained Contained
Average TREO Mineral
TREO
Tonnes ppm kg kg
Area one Inferred
Resource 1,000,000 300 300,000 200,000
Area two
Inferred Resource 2,000,000 450 900,000 400,000
TOTAL
INFERRED
RESOURCES 3,000,000 400 1,200,000 600,000"""

    def test_wrapped_header_and_mass_units(self):
        items = list(wrapped_totals(self.statement, self.title))
        self.assertEqual(
            [v[:3] for v in items],
            [
                ("inf_ore_mt", "3,000,000", "t"),
                ("inf_treo_grade", "400", "ppm"),
                ("inf_treo_kt", "1,200,000", "kg"),
            ],
        )
        self.assertEqual(items[-1][-1]["value_check"]["status"], "PASS")

    def test_reject_wrong_chemistry_scope_or_closure(self):
        for old, new in [
            ("400 1,200,000", "410 1,200,000"),
            ("300,000", "309,000"),
            ("ppm kg", "ppm t"),
            ("Average TREO", "Average zircon"),
            ("TOTAL", "New Table 5 TOTAL"),
            ("450", "650"),
        ]:
            with self.subTest(change=new):
                self.assertFalse(list(wrapped_totals(self.statement.replace(old, new), self.title)))

    def test_mixed_total_is_not_an_inferred_measurement(self):
        caption = "Table 2: Indicated and Inferred TREO Mineral Resource"
        body = (
            "Indicated Mineral Resource of 5 Mt of 600 ppm TREO. "
            "Tonnes TREO* Fe Deposit Category (Mt) (ppm) Indicated 5 600 1 Inferred 5 400 2 "
            "Indicated + 10 500 1 Inferred Other Inferred 10 300 1 Indicated + TOTAL 20 400 2 Inferred "
        )

        def parse(text):
            return [v[:2] for v in indicated_component(text + caption, caption)]

        self.assertEqual(parse(body), [("mi_ore_mt", "5"), ("mi_treo_grade", "600")])
        self.assertFalse(parse(body.replace("TOTAL 20", "TOTAL 42")))
        self.assertFalse(parse(body.replace("of 600", "of 430")))
        self.assertFalse(parse("Measured 1 410 " + body))

    def test_locations_are_not_verdicts(self):
        parent = {
            "inputs": {"field_binding_loop": {"baseline_candidate_id": "prior", "positioned_ocr_sha256": "p"}}
        }
        display = {
            "projects": [
                {
                    "project_id": "a",
                    "cells": {"x": {"status": "NOT_REPORTED", "status_reason": "SOURCE_NOT_DISCLOSED"}},
                }
            ]
        }
        row = {"project_id": "a", "column_id": "x"}
        prior = {"additional_attempt_index": {}, "terminal_ledger": [row | {"state": "NOT_IN_SOURCES"}]}
        archive = {
            "additional_attempt_index": {},
            "attempts": [row | {"before": "old", "attempts": ["hash"], "binding_attempts": [{"verdict": True}]}],
        }
        for digest, packet in [("other", "p"), ("prior", "bad")]:
            with self.assertRaises(ValueError):
                reopen_locations(display, parent, prior, {"candidate_id": digest}, archive, packet)
        reopen_locations(display, parent, prior, {"candidate_id": "prior"}, archive, "p")
        self.assertEqual(prior["attempts"][0]["binding_attempts"], [])
        self.assertEqual(prior["terminal_ledger"][0]["state"], "UNRESOLVED")

    def test_shadow_only_unique_document_position(self):
        def label(row):
            return shadow_column(("a" * 64, "project", "issuer", "family"), 1, row, "ore_mt", 14, ["14", "550"])

        row = "Ore    TREO\nTotal  14  550"
        item = label(row)
        self.assertEqual(item["partition"], "TRAIN")
        self.assertEqual(item["role"], "TONNAGE")
        self.assertIsNone(label(row + "\nInferred  14  550"))
        self.assertIsNone(label(row.replace("550", "505")))

    def test_rejected_anchor_never_proves_absence(self):
        from au_ree_v3.census_terminal_review import review_gap
        from types import SimpleNamespace

        anchor = {"sha256": "src", "page": 3, "quote": "Table 1", "locator": "table"}
        project = {"cells": {"mre_scope": {"entries": [{"evidence": anchor}]}}}
        mark = {"attempts": [], "binding_attempts": []}
        review = {
            "selection": {"tables": [dict(anchor, table_id="t", blocking_reason="COLUMN_ROLE")], "tied": []},
            "documents": [{"all_pages_read": True, "sha256": "src"}],
            "section_readback": [],
        }
        for gate in ("COLUMN_ROLE", "RESOURCE_STATEMENT_UNBOUND", "PUBLICATION_DATE_UNBOUND"):
            state, ev = review_gap(
                ("pid", "mi_ore_mt"),
                mark,
                {"open_blocker": "EVIDENCE_UNBOUND"},
                project,
                review | {"section_blocker": gate},
                SimpleNamespace(pages=lambda h: ["table"]),
                {},
                set(),
            )
            self.assertEqual(state, "NEEDS_RESEARCHER_DECISION")
            self.assertEqual(ev["failed_condition"], gate)
            self.assertEqual(ev["rejected_tables_at_anchor"], ["t"])

    def test_fine_grade_never_produces_whole_ore_content(self):
        from au_ree_v3.resource_section import recover_section
        from types import SimpleNamespace

        text = "Inferred Mineral Resource Estimate. 10Mt at 900ppm Total Rare Earth Oxides (TREO) of rare earth material (using 300ppm TREO cut-off) within the -40µm size fraction"
        table = (
            "Table 1. Field Inferred Mineral Resource Estimate of Rare Earth Oxides using a cut-off of 300ppm TREO "
            "-40µm -40µm TREO TREO (m3) (t) (g/cm3) % (t) (ppm) (t) (ppm) "
            "5,000,000 10,000,000 2.0 50.0 5,000,000 900 4,500 200"
        )
        record = {
            "statement_id": "s",
            "value": "300 ppm TREO",
            "evidence": {
                "sha256": "sha",
                "page": 1,
                "quote": "Inferred Mineral Resource Estimate",
                "locator": "page 1",
            },
        }
        cells = {
            "mre_scope": {"entries": [record | {"value": "deposit"}]},
            "mre_cutoff": {"entries": [record]},
            "inf_ore_mt": {"entries": []},
        }
        decision = SimpleNamespace(
            status="ELIGIBLE", publication_date="2025-07-03", decision_id="ok", to_dict=lambda: {}
        )
        scope = {"sha": {"receipt_sha256": "receipt", "sha256": "sha", "url": "doc"}}
        fields = ["inf_ore_mt", "inf_treo_grade", "inf_treo_kt"]

        def attempt(page, cutoff):
            marks = {("p", f): {"binding_attempts": []} for f in fields}
            offers = {}
            recover_section(
                {"cells": cells, "project_id": "p"},
                fields,
                scope,
                SimpleNamespace(pages=lambda h: [text, page]),
                {"receipt": decision},
                cutoff,
                marks,
                offers,
                {},
            )
            return {f: rows[0]["entry"] for (_, f), rows in offers.items()}

        result = attempt(table, "2025-07-04")
        self.assertEqual(set(result), {"inf_ore_mt", "inf_treo_grade"})
        self.assertEqual(result["inf_treo_grade"]["material"], "-40µm size fraction")
        self.assertFalse(attempt(table.replace("50.0", "57.0"), "2025-07-04"))
        self.assertFalse(attempt(table, "2025-07-02"))
