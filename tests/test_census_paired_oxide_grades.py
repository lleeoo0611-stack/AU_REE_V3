"""Keep as-printed primary ore grades separate from neighbouring oxide proportions."""

from copy import deepcopy
import json
from types import SimpleNamespace
from unittest import TestCase

from au_ree_v3.census_display_paired_oxides import (
    paired_cerium_mass, paired_original_oxide_grades, read_issuer_resource_dytb, reconcile_reported_dytb_mass,
    verify_magnet_group_definition,
)
from au_ree_v3.census_resource_quantity_lanes import read_quantity_lane
from au_ree_v3.documents import PDFDocument


def _line(columns):
    line = [" "] * 132
    for start, value in columns:
        line[start:start + len(value)] = value
    return "".join(line).rstrip()


class ReportedDyTbEndowmentTests(TestCase):
    def test_published_mass_stays_with_its_printed_deposit_and_resource_role(self):
        sha = "a" * 64
        related = "The Example Rare Earth Mineral Resources estimate is now 100 million tonnes."
        statement = "The Example deposit mineral resource now contains 29,800 combined tonnes of terbium and dysprosium oxides."
        pin = {"subject": "Example deposit", "report_date": "2024-08-05",
               "notice_date": {"page": 1, "locator": "PDF page 1, line 1", "quote": "5 August 2024"},
               "related_resource": {"page": 1, "locator": "PDF page 1, line 2", "quote": related},
               "quantity": {"page": 2, "locator": "PDF page 2, line 1", "quote": statement}}
        context = {"statement_id": "original-context", "evidence": {"page": 1, "quote": related, "sha256": sha}}

        def read(text, *, estimate=context, date="2024-08-05"):
            actual = {**pin, "report_date": date, "quantity": {**pin["quantity"], "quote": text}}
            document = PDFDocument(sha, (f"5 August 2024\n{related}", text), "fixture")
            return read_issuer_resource_dytb(document, actual, estimate)

        self.assertEqual(read(statement)[:2], ("29,800", "Example deposit mineral resource"))
        for text in (statement.replace("mineral resource", "ore reserves"),
                     statement.replace("terbium and dysprosium", "neodymium and praseodymium"),
                     statement.replace("Example deposit", "Neighbour deposit")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                read(text)
        with self.assertRaises(ValueError):
            read(statement, date="2024-08-06")
        with self.assertRaises(ValueError):
            read(statement, estimate={**context, "evidence": {**context["evidence"], "sha256": "b" * 64}})

    def test_only_reconciles_both_original_components_at_declared_precision(self):
        bounds = reconcile_reported_dytb_mass("5,000", ("4,272", "719"), significant_figures=1)
        self.assertEqual(tuple(map(str, bounds)), ("4500", "5500"))
        for token, parts, significant in (("7,000", ("4,272", "719"), 1), ("5,000", ("4,272", "719"), 4),
                                          ("5,000", ("4,272",), 1), ("5,000", ("4,900", "0"), 1)):
            with self.subTest(token=token, parts=parts, significant=significant), self.assertRaises(ValueError):
                reconcile_reported_dytb_mass(token, parts, significant_figures=significant)

    def test_reconciled_magnet_group_distinguishes_the_two_named_bases(self):
        matching = ("Nd2O3", "Pr6O11", "Dy2O3", "Tb4O7")
        disputed = ("Nd2O3", "Eu2O3", "Dy2O3", "Tb4O7")
        components = {key: {"literal": number} for key, number in {
            "Nd2O3": "154.7", "Pr6O11": "37.4", "Dy2O3": "34.9", "Tb4O7": "5.9", "Eu2O3": "13.3",
        }.items()}
        self.assertEqual(verify_magnet_group_definition("233", components, matching, disputed, ceiling=1_000_000),
                         ("232.5", "233.5"))
        with self.assertRaises(ValueError):
            verify_magnet_group_definition("209", components, matching, disputed, ceiling=1_000_000)
        for alternate in ("37.4", "-0.1"):
            with self.subTest(alternate=alternate), self.assertRaises(ValueError):
                updated = {**components, "Eu2O3": {"literal": alternate}}
                verify_magnet_group_definition("233", updated, matching, disputed, ceiling=1_000_000)

    def test_parenthesized_grade_heading_is_not_an_adjacent_quantity(self):
        heading = _line([(0, "Class"), (30, "(TREO ppm)"), (58, "(MREO ppm)")])
        total = _line([(0, "Total"), (34, "889"), (62, "233")])
        doc = PDFDocument("a" * 64, (f"{heading}\n{total}",), "native-pdf-layout")
        lane = {"heading": (1, "(MREO ppm)"), "unit": "ppm", "row": 2}
        self.assertEqual(read_quantity_lane(doc, 1, lane)[0], "233")
        self.assertIsNone(read_quantity_lane(doc, 1, {**lane, "unit": "t"}))


class CensusPairedCeriumMass(TestCase):
    def setUp(self):
        self.source = "a" * 64
        self.caption = "Table 1 – Example Mineral Resource"
        self.chemistry = ("TREO = La2O3 + CeO2 + Pr6O11 + Nd2O3 + Sm2O3 + Eu2O3 + Gd2O3 + "
                          "Tb4O7 + Dy2O3 + Ho2O3 + Er2O3 + Tm2O3 + Yb2O3 + Lu2O3 + Y2O3")
        self.exclusion = "TREO-CeO2 = TREO grade minus CeO2"
        self.dry = "Tonnages are estimated on a dry basis."
        self.panel = "\n".join((
            self.caption, _line([(0, "Class"), (15, "Tonnes"), (33, "TREO"), (46, "TREO-CeO2")]),
            _line([(16, "(Mt)"), (33, "(ppm)"), (46, "(ppm)")]),
            _line([(0, "Total"), (20, "98"), (33, "890"), (48, "660")]),
            self.chemistry, self.exclusion,
        ))
        self.project = {"project_id": "project", "cells": {"el_ceo2": {"entries": []}},
                        "oxide_table_review": {"sha256": self.source, "combined_only_fields": ["el_ceo2"],
                                               "temporal_decision_id": "decision", "statement_id": "statement",
                                               "selected_row_locator": "PDF page 1, line 4"}}
        self.profile = {"schema": "census-paired-cerium-mass-v1", "sources": {self.source: {
            "panel": {"anchor": self.anchor(1, 1, self.caption), "anchor_end": 1, "tiers": [2, 3],
                      "alignment": "NEAREST_HEADER"},
            "total_row": 4, "chemistry": self.anchor(1, 5, self.chemistry),
            "exclusion": self.anchor(1, 6, self.exclusion), "dry_ore": self.anchor(2, 1, self.dry),
        }}}
        base = {"project_id": "project", "release_id": "release", "source_sha256": self.source,
                "source_table": self.caption, "source_row": "Total", "physical_page": "1", "scope_id": "scope",
                "scope": "Example", "statement_id": "statement", "category": "INFERRED_ONLY", "effective_date": "",
                "temporal_decision_id": "decision", "value_origin": "FORMAL_SELECTION", "temporal_status": "ELIGIBLE",
                "material_basis": "WHOLE_ORE", "chemical_basis": "TREO", "denominator_basis": "WHOLE_ORE",
                "metadata_evidence": json.dumps({"cutoff_grade": "430", "cutoff_unit": "ppm",
                                                 "cutoff_analyte": "TREO-CeO2", "effective_date_upper_bound": "2023-06-14"})}
        self.statuses = {
            ("project", "ore_mt"): {**base, **self.selected("Tonnes", "98", "Mt", "98", "Mt", "21-22")},
            ("project", "treo_grade_pct"): {**base, **self.selected("TREO", "890", "ppm", "0.0890", "%", "34-36")},
        }
        self.edition = {self.source: {"sha256": self.source, "receipt_sha256": "receipt", "project_ids": ["project"],
                                     "final_url": "https://issuer.example/report.pdf"}}
        self.temporal = SimpleNamespace(status="ELIGIBLE", source_sha256=self.source, decision_id="source-decision",
                                        publication_date="2023-06-14")

    @staticmethod
    def anchor(page, line, quote):
        return {"page": page, "locator": f"PDF page {page}, line {line}", "quote": quote}

    @staticmethod
    def selected(heading, token, raw_unit, value, unit, columns):
        return {"source_column": heading, "raw_value": token, "raw_unit": raw_unit, "value": value, "unit": unit,
                "observation_id": heading, "locator": f"PDF page 1, line 4, columns {columns}; native table",
                "precision": json.dumps({"token": token, "unit": raw_unit,
                                         "rounding_interval": [str(int(token) - .5), str(int(token) + .5)]})}

    def replay(self, *, panel=None, dry=None, statuses=None):
        doc = PDFDocument(self.source, (panel or self.panel, dry or self.dry), "native-pdf-layout")
        return paired_cerium_mass(self.project, statuses or self.statuses, self.edition,
                                  SimpleNamespace(document=lambda _: doc), {"receipt": self.temporal}, self.profile)

    def test_registered_formula_from_the_same_selected_row(self):
        value, proof, fields = self.replay()
        self.assertEqual((value, fields["unit"], fields["category"]), ("22.54", "kt", "INFERRED_ONLY"))
        self.assertEqual(proof["metadata"]["rounding_interval"], ["22.32750", "22.75350"])
        self.assertEqual([(part["value"], part["unit"]) for part in proof["metadata"]["operands"]],
                         [("98", "Mt"), ("890", "ppm"), ("660", "ppm")])
        self.assertEqual(fields["input_observation_ids"], ["Tonnes", "TREO"])
        self.assertEqual(fields["temporal_decision_id"], "decision")
        self.assertEqual(proof["metadata"]["source_temporal_decision_id"], "source-decision")
        self.assertNotIn("VERIFIED", fields["badges"])

    def test_refuses_foreign_scope_revised_edition_or_role_and_precision_mismatch(self):
        for mismatch in ({"scope_id": "foreign"}, {"source_sha256": "new"}, {"denominator_basis": "CONCENTRATE"},
                         {"value": "0.0889"}, {"locator": "PDF page 1, line 3"}, {"precision": "{}"}):
            with self.subTest(mismatch=mismatch):
                statuses = deepcopy(self.statuses)
                statuses["project", "treo_grade_pct"].update(mismatch)
                self.assertIsNone(self.replay(statuses=statuses))

    def test_refuses_ambiguous_header_negative_grade_difference_and_foreign_notes(self):
        for changed in (self.panel.replace("TREO-CeO2", "MREO", 1), self.panel.replace("660", "890"),
                        self.panel.replace(self.chemistry, "Table 2 – Unrelated\n" + self.chemistry),
                        self.panel.replace(self.exclusion, "TREO-CeO2 = TREO grade minus CeO2 and Y2O3")):
            with self.subTest(panel=changed):
                self.assertIsNone(self.replay(panel=changed))
        self.assertIsNone(self.replay(dry="Wet tonnages"))
        self.temporal.status = "INELIGIBLE"
        self.assertIsNone(self.replay())


class CensusPairedOxideGrades(TestCase):
    def setUp(self):
        self.project = SimpleNamespace(name="Example Creek Project", project_id="AU-00000000000000000000")
        self.sha, self.receipt = "a" * 64, "b" * 64
        self.primary = "Table 1: Example Creek Project Mineral Resource at 1% cut-off, for full results refer to Appendix 1."
        self.caption = "Table 2: Example Creek Project Magnet Rare Earth assemblage at 1% cut-off; for full results refer to Appendix 1."
        self.appendix = "Appendix 1: Example Creek Project Maiden Mineral Resource Estimate"
        self.cutoff = "Mineralisation reported above a cut-off grade of 1.0% total heavy minerals (HM)."
        self.entries = {
            "mre_scope": [{"origin": "ESTIMATE_CONTEXT", "evidence": {
                "sha256": self.sha, "page": 1, "locator": "PDF page 1, line 1", "quote": self.primary,
            }}],
            "mre_cutoff": [{"scope": self.appendix, "evidence": {
                "sha256": self.sha, "page": 3, "quote": self.cutoff,
                "metadata": {"cutoff": {"unit": "%", "amount": "1.0", "analyte": "total heavy minerals (HM)"}},
            }}],
            "el_nd2o3": [{"value": "0.45", "unit": "%"}],
        }
        self.panel = "\n".join([
            self.caption, "In-Situ Grades – Magnetic Rare Earth Oxides",
            _line([(0, "JORC"), (54, "Pr6O11"), (74, "Nd2O3"), (94, "Tb4O7")]),
            _line([(0, "Category"), (46, "ppm"), (56, "% TREO"), (66, "ppm"), (76, "% TREO"), (86, "ppm"), (96, "% TREO")]),
            _line([(0, "Total"), (46, "28"), (57, "4.3%"), (66, "90"), (76, "14.0%"), (86, "3"), (97, "0.5%")]),
        ])
        self.edition = {"sha256": self.sha, "receipt_sha256": self.receipt, "project_ids": [self.project.project_id],
                        "final_url": "https://issuer.example/report.pdf"}
        self.decision = SimpleNamespace(source_sha256=self.sha, status="ELIGIBLE", publication_date=None, decision_id="checked")

    def replay(self, panel=None, entries=None, eligibility=None):
        doc = PDFDocument(self.sha, (self.primary, panel or self.panel, f"{self.appendix}\n{self.cutoff}"), "native-pdf-layout")
        return list(paired_original_oxide_grades(
            entries or self.entries, self.project, {self.sha: self.edition}, SimpleNamespace(document=lambda _: doc),
            eligibility if eligibility is not None else {self.receipt: self.decision},
        ))

    def test_matching_ore_grades_keep_adjacent_treo_shares_separate(self):
        records = self.replay()
        self.assertEqual([(col, val, fields["unit"]) for col, val, _, fields in records],
                         [("el_pr6o11", "28", "ppm"), ("el_tb4o7", "3", "ppm")])
        self.assertEqual([proof["metadata"]["adjacent_treo_share"]["text"] for _, _, proof, _ in records],
                         ["4.3%", "0.5%"])
        self.assertTrue(all(fields["category"] == "TOTAL" for _, _, _, fields in records))

    def test_panel_requires_original_scope_cutoff_class_denominator_and_time(self):
        for changed in (
            self.panel.replace("Appendix 1", "Appendix 2"), self.panel.replace("1% cut-off", "2% cut-off"),
            self.panel.replace("In-Situ Grades", "Concentrate Grades"), self.panel.replace("Total", "Sample"),
            self.panel.replace("% TREO", "% HM"), self.panel.replace("Tb4O7", "Tb2O3"),
            self.panel.replace("Example Creek Project", "Example Hill Project"),
            self.panel + "\n" + self.panel.splitlines()[-1],
        ):
            self.assertEqual(self.replay(panel=changed), [])
        self.assertEqual(self.replay(eligibility={}), [])
        entries = deepcopy(self.entries)
        entries["mre_cutoff"][0]["evidence"]["metadata"]["cutoff"]["amount"] = "0.1"
        self.assertEqual(self.replay(entries=entries), [])

    def test_bound_layout_scope_replays_before_json_serialization(self):
        self.project.name = "Example Creek Mineral Sands Project — Issuer"
        entries = deepcopy(self.entries)
        proof = entries["mre_scope"][0]["evidence"]
        proof["metadata"] = {"rule": "reviewed-resource-statement-context-v1", "scope_anchors": (
            {"text": self.primary, "physical_page": 1, "locator": "PDF page 1, line 1"},
        )}
        self.assertEqual(len(self.replay(entries=entries)), 2)
        proof["metadata"]["scope_anchors"][0]["physical_page"] = 2
        self.assertEqual(self.replay(entries=entries), [])
