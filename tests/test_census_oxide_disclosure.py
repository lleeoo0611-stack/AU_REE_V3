from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_class_disclosure import unpopulated_display_status
from au_ree_v3.census_archived_oxides import (
    _verified_historical_group_cells, archived_resource_oxide_cells, archived_oxide_export_label,
)
from au_ree_v3.census_oxide_disclosure import scoped_oxide_disclosure, scoped_zero_oxide_count
from au_ree_v3.documents import PDFDocument
from au_ree_v3.resource_table_binding import candidate_numeric_spans


class ArchivedOxidePanelTests(unittest.TestCase):
    def test_historical_group_requires_same_published_row_and_column(self):
        columns = (
            ("edition", ("MEC Jan", "2025")), ("cutoff", ("CUTOFF", "ppm", "330")),
            ("mass", ("Tonnage", "Mt", "247")), ("group", ("NdPr", "ppm", "88")),
        )
        positions = {}
        for index, (name, texts) in enumerate(columns):
            keys = ("edition_month", "edition_year") if name == "edition" else (
                f"{name}_label", f"{name}_unit", "mass" if name == "mass" else f"{name}_value",
            )
            for key, text, y in zip(keys, texts, (12, 30) if name == "edition" else (0, 10, 30)):
                positions[key] = {"box_image_pixels": [index * 20, y, index * 20 + 18, y + 8], "text": text}
        positions.update(combined_grade={"box_image_pixels": [82, 30, 97, 38], "text": "520"},
                         contained={"box_image_pixels": [100, 30, 118, 38], "text": "128,690"})
        total, cutoff = {"ore": "247.5", "grade": "520"}, {"amount": "330"}
        self.assertEqual(_verified_historical_group_cells(positions, total, cutoff, "January", "2025"),
                         ("88", ("87.5", "88.5")))
        changes = (("edition_month", {"text": "MEC Apr"}), ("group_unit", {"text": "%"}),
                   ("combined_grade", {"text": "410"}), ("group_value", {"box_image_pixels": [40, 30, 58, 38]}),
                   ("group_value", {"box_image_pixels": [60, 50, 78, 58]}))
        for key, mutation in changes:
            with self.subTest(key=key, mutation=mutation):
                variant = {**positions, key: {**positions[key], **mutation}}
                with self.assertRaises(ValueError):
                    _verified_historical_group_cells(variant, total, cutoff, "January", "2025")

    def facts(self, *, tonnage="320,000", unit="ppm", estimate="2026-08", eligibility="ELIGIBLE",
              status="NOT_REPORTED", subject="Example Hill", domain="Total"):
        def grid(*values):
            return "".join(str(value).center(14) for value in values)

        def anchor(page, line, quote):
            return {"page": page, "locator": f"PDF page {page}, line {line}", "quote": quote}

        def panel(page, title, extra):
            return {"anchor": anchor(page, 1, title), "anchor_end": 1, "tiers": [2, 3],
                    "alignment": "NEAREST_HEADER", "row": 4, "row_label": extra, "tonnage": "TONNES", "grade": "TREO"}

        sha = "a" * 64
        cover = ("11 August 2025", "Example Hill Mineral Resource Estimate", "2012 JORC Code",
                 "Tonnages were estimated on a dry basis.")
        resource = "Table 1: Example Hill August 2025 MRE (≥330ppm TREO cut-off grade)"
        composition = f"Table 2: {subject} August 2025 MRE composition (≥330ppm TREO cut-off grade)"
        pages = (cover, (resource, grid("", "TONNES", "TREO"), grid("", "(t)", "(ppm)"), grid("TOTAL", "320,000", "510")),
                 (composition, grid("DOMAIN", "CLASSIFICATION", "TONNES", "TREO", "Nd2O3"),
                  grid("", "", "(t)", "(ppm)", f"({unit})"), grid(domain, "TOTAL", tonnage, "510", "22.5")))
        doc = PDFDocument(sha, tuple("\n".join(page) for page in pages), "native")
        pin = {"project_id": "project", "source_sha256": sha, "subject": "Example Hill",
               "publication": anchor(1, 1, cover[0]), "release_scope": anchor(1, 2, cover[1]),
               "classification": anchor(1, 3, cover[2]), "material": anchor(1, 4, cover[3]),
               "resource": panel(2, resource, "TOTAL"), "composition": panel(3, composition, domain), "species": ["Nd2O3"]}
        profile = {"schema": "census-archived-oxide-panels-v1", "panels": [pin]}
        project = {"project_id": "project", "name": "Example Hill Project", "cells": {
            "mre_date": {"entries": [{"statement_date": estimate}]}, "el_nd2o3": {"status": status},
        }}
        edition = {"sha256": sha, "receipt_sha256": "capture", "final_url": "https://example.com/source.pdf"}
        temporal = SimpleNamespace(status=eligibility, cutoff="2026-12-01", publication_date=None, decision_id="proof")
        return list(archived_resource_oxide_cells(project, {sha: edition}, SimpleNamespace(document=lambda _: doc),
                                                  {"capture": temporal}, {"census_archived_oxide_panels_v1": profile}))

    def test_archived_cell_preserves_value_scope_and_visible_version(self):
        (field, value, proof, details), = self.facts()
        self.assertEqual((field, value, details["basis"], proof["published_at"]), ("el_nd2o3", "22.5", "Nd2O3", "2025-08-11"))
        self.assertEqual(proof["metadata"]["current_estimate_month"], "2026-08")
        self.assertEqual(archived_oxide_export_label({"value": value, **details}), "22.5 ppm · historical MRE 2025-08")

    def test_archive_does_not_substitute_other_scopes_units_or_values(self):
        for case in ({"tonnage": "319,000"}, {"unit": "%"}, {"estimate": "2025-08"}, {"estimate": ""},
                     {"eligibility": "INELIGIBLE"}, {"status": "PRESENT"}, {"subject": "Neighbor Hill"}, {"domain": "MIN"}):
            with self.subTest(case=case):
                self.assertEqual(self.facts(**case), [])

    def appendix(self, *, oxide="160", outside_row="-", leaf="Nd 2 O 3", published="2025-02-01", status="ELIGIBLE"):
        def row(*values):
            return "".join(value.center(14) for value in values)

        def anchor(page, line, quote):
            return dict(page=page, locator=f"PDF page {page}, line {line}", quote=quote)

        appendix = ("Example Hill acquisition", "RNS Number : 1234A", "07 September 2023", "Example Hill resource release",
                    "REE material in the North and South areas", "Mineral Resource classified as Inferred", "JORC 2012")
        title = "Table 1: Example Hill Project 2023 JORC MRE Update"
        before, parent = "Gold Resource", "Rare Earth Resource"
        cutoff = "Rare Earth Mineral Resources reported above a cut-off grade of 320 ppm TREO-Ce"
        table = (title, " " * 43 + before, " " * 84 + parent, row("Category", "Deposit", "Tonnes", "Au", "Ounces", "Tonnes", "TREO", leaf),
                 row("", "", "Mt", "g/t", "oz", "Mt", "ppm", "ppm"), row("Indicated", "Gold only", "2.5", "1.7", "400", "-", "-", outside_row),
                 row("Inferred", "North", "2.0", "1.0", "300", "20.0", "650", "100"),
                 row("Inferred", "South", "3.0", "2.0", "800", "30.0", "750", "200"),
                 row("Total", "", "7.5", "1.5", "1,500", "50.0", "710", oxide), cutoff)
        sha = "a" * 64
        doc = PDFDocument(sha, ("\n".join(appendix), "\n".join(table)), "native")
        panel = dict(anchor=anchor(2, 1, title), anchor_end=1, tiers=[4, 5], row=9, row_label="Total",
                     alignment="NEAREST_HEADER", tonnage="Tonnes", grade="TREO", mass_unit="Mt", adjacent_lane="Ounces",
                     label_rows=[6, 7, 8, 9], components=[7, 8], parent=anchor(2, 3, parent),
                     competing_parent=anchor(2, 2, before), cutoff=anchor(2, 10, cutoff))
        pin = dict(project_id="example", subject="Example Hill", source_sha256=sha, species=["Nd2O3"], composition=panel,
                   publication=anchor(1, 3, appendix[2]), release_scope=anchor(1, 4, appendix[3]),
                   material=anchor(1, 5, appendix[4]), classification=anchor(1, 6, appendix[5]),
                   appendix=dict(cover=anchor(1, 1, appendix[0]), release_identifier=anchor(1, 2, appendix[1]),
                                 code=anchor(1, 7, appendix[6])))
        profile = dict(schema="census-archived-oxide-panels-v1", panels=[pin])
        project = dict(project_id="example", name="Example Hill Project", cells={
            "mre_date": {"entries": [{"statement_date": "2026-08"}]}, "el_nd2o3": {"status": "NOT_REPORTED"},
        })
        edition = dict(sha256=sha, receipt_sha256="b" * 64, final_url="https://example.com/appendix.pdf")
        temporal = SimpleNamespace(status=status, cutoff="2026-12-01", publication_date=published, decision_id="proof")
        with patch("au_ree_v3.census_archived_oxides._appendix_original", return_value=(edition, temporal, doc)):
            return list(archived_resource_oxide_cells(project, {}, None, {}, {"census_archived_oxide_panels_v1": profile},
                                                      cutoff=temporal.cutoff))

    def test_appendix_reads_only_ree_child_lanes_and_preserves_both_dates(self):
        (field, value, evidence, reading), = self.appendix()
        self.assertEqual((field, value, reading["statement_date"], evidence["published_at"]),
                         ("el_nd2o3", "160", "2023-09", "2025-02-01"))
        self.assertEqual(evidence["metadata"]["whole_project_total"]["Tonnes"]["literal"], "50.0")
        self.assertEqual(evidence["metadata"]["appendix_publication"]["historical_release_day"], "2023-09-07")

    def test_appendix_rejects_impure_scope_and_inconsistent_original_totals(self):
        for variant in ({"oxide": "166"}, {"outside_row": "2"}, {"leaf": "Au"},
                        {"published": "2023-01-01"}, {"status": "INELIGIBLE"}):
            with self.subTest(variant=variant):
                self.assertEqual(self.appendix(**variant), [])


class ScopedOxideDisclosureTests(unittest.TestCase):
    def disclosure(self, column, *, separator="", claimed_heading=None, display_oxide=False):
        heading = "Mineral Resources as at Aug-22 (economic cut-off of A$5/t mine gate value):"
        lines = (heading, "Resource Category   Tonnes    Zircon    Total HM    " + column,
                 "                    (Mt)      (%)       (%)         (%)",
                 "Indicated           100       0.95      3.20        0.2", separator,
                 "Total               240       0.80      4.30        0.1")
        sha = "a" * 64
        original = PDFDocument(sha, ("\n".join(lines),), "native")
        value = candidate_numeric_spans(lines[-1], 1, 6)[0]
        metadata = {"rule": "reviewed-resource-statement-context-v1", "temporal_decision_id": "b" * 64,
                    "measurement_locator": value.locator,
                    "scope_anchors": [{"physical_page": 1, "locator": "PDF page 1, line 1",
                                       "text": claimed_heading or heading}]}
        entry = {"scope": heading, "statement_id": "selected", "evidence": {
            "sha256": sha, "page": 1, "url": "https://example.com/resource.pdf", "metadata": metadata}}
        entries = {"mre_scope": [entry]}
        if display_oxide:
            entries["el_tb4o7"] = [{"value": "0.23"}]
        return scoped_oxide_disclosure(entries, SimpleNamespace(document=lambda _: original))

    def test_named_table_with_mineral_and_combined_grade_can_explain_a_missing_value(self):
        proof = self.disclosure("TREO + Y2O3")
        self.assertEqual(proof["statement_id"], "selected")
        self.assertEqual(proof["locator"], "PDF page 1, lines 2-3")
        self.assertIn("TREO + Y2O3", proof["quote"])
        field = {"id": "el_y2o3", "applicability": "RESOURCE_ESTIMATE"}
        self.assertEqual(unpopulated_display_status(field, {}, (), True, False, False, None, proof),
                         ("NOT_REPORTED", "SOURCE_NOT_DISCLOSED", ()))
        self.assertEqual(unpopulated_display_status(field, {}, (), True, False, True, None, proof),
                         ("NEEDS_VERIFICATION", "EVIDENCE_UNBOUND", ()))

    def test_individual_part_or_scope_conflict_remains_open(self):
        for oxide in ("Y2 O 3", "Nd₂O₃", "Dy2O3 + Tb4O7"):
            with self.subTest(oxide=oxide):
                self.assertIsNone(self.disclosure(oxide))
        self.assertIsNone(self.disclosure("TREO + Y2O3", separator="Table 2: Updated Mineral Resources"))
        self.assertIsNone(self.disclosure("TREO + Y2O3", claimed_heading="Unrelated Mineral Resource"))
        self.assertIsNone(self.disclosure("TREO + Y2O3", display_oxide=True))

    def test_partial_disclosure_leaves_reported_and_legacy_fields_open(self):
        caption = "Table 1: Example Project Mineral Resource Estimate"
        header = "Category    Tonnes    TREO    Nd2O3    HREO"
        total = "Total       46.1      1200    210      40"
        sha = "a" * 64
        evidence = {"sha256": sha, "page": 1, "url": "https://example.com/example.pdf",
                    "metadata": {"temporal_decision_id": "eligible"}}
        scope = {"scope": caption, "statement_id": "scope", "evidence": evidence}
        measure = {"scope": caption, "statement_id": "table", "origin": "AS_REPORTED_RESOURCE",
                   "evidence": {**evidence, "quote": total, "locator": "PDF page 1, line 4, columns 31-33"}}
        key = "census_complete_oxide_headers_v1"
        project = SimpleNamespace(project_id="example")

        def review(heading=header, witness=measure, extra=""):
            pin = {"project_id": "example", "sha": sha, "page": 1, "scope": caption, "selected_row": 4,
                   "expected_numeric_columns": 4, "caption": {"line": 1, "text": caption},
                   "headers": [{"line": 2, "text": heading}]}
            document = PDFDocument(sha, ("\n".join((caption, heading, extra, total)),), "native")
            profile = {key: {"schema": key.replace("_", "-"), "records": [pin]}}
            return scoped_oxide_disclosure({"mre_scope": [scope], "el_nd2o3": [witness]},
                    SimpleNamespace(document=lambda _: document), project, profile)

        proof = review()
        self.assertEqual(proof["scope_of_absence"], "REVIEWED_TABLE_PANEL")
        self.assertEqual(proof["pending_oxide_fields"], ("el_nd2o3",))
        field = {"id": "el_ceo2", "applicability": "RESOURCE_ESTIMATE"}
        self.assertEqual(unpopulated_display_status(field, {}, (), True, False, False, None, proof),
                         ("NOT_REPORTED", "SOURCE_NOT_DISCLOSED", ()))
        self.assertEqual(unpopulated_display_status(field, {}, (), True, False, True, None, proof),
                         ("NEEDS_VERIFICATION", "EVIDENCE_UNBOUND", ()))
        self.assertIsNone(review(heading=header.replace("HREO", "CeO2")))
        self.assertIsNone(review(extra="Table 2: Updated Mineral Resources"))
        self.assertIsNone(review(witness={**measure, "scope": "Another resource estimate"}))
        self.assertIsNone(review(witness={**measure, "evidence": {**measure["evidence"], "metadata": {
            "temporal_decision_id": "other-date"}}}))

    def native_disclosure(self, column, *, attached_scope=True, other_table=False):
        caption = "Table 1: Example Project Mineral Resource"
        lines = ("On a 100% Example Project basis.", caption,
                 f"Category    M Tonnes    % TREO    {column}    TREO t",
                 "Sub-total   24.48       0.90      0.33          219,657",
                 "Table 2: Other Mineral Resource" if other_table else "Inferred    5.45     1.05      0.31     57,298",
                 "Total       29.93       0.93      0.32          276,955")
        sha = "a" * 64
        document = PDFDocument(sha, ("\n".join(lines),), "native")
        value = candidate_numeric_spans(lines[3], 1, 4)[0]
        metadata = {"projection": "bound-resource-statement-context-v1",
                    "measurement_rule": "census-display-original-facts-v1",
                    "temporal_decision_id": "b" * 64, "measurement_locator": value.locator}
        if attached_scope:
            metadata["whole_project_basis"] = {"quote": lines[0], "locator": "PDF page 1, line 1"}
        evidence = {"sha256": sha, "page": 1, "url": "https://example.com/original.pdf",
                    "quote": caption, "locator": "PDF page 1, line 2", "metadata": metadata}
        entry = {"scope": caption, "statement_id": "project", "evidence": evidence}
        return scoped_oxide_disclosure({"mre_scope": [entry]}, SimpleNamespace(document=lambda _: document))

    def test_only_a_combined_oxide_with_bound_project_scope_is_unreported_in_this_grid(self):
        proof = self.native_disclosure("% Nd₂O₃+Pr₆O₁₁")
        self.assertEqual(proof["locator"], "PDF page 1, line 3")
        self.assertEqual(proof["total_row_locator"], "PDF page 1, line 6")
        self.assertIsNone(self.native_disclosure("% Nd2O3"))
        self.assertIsNone(self.native_disclosure("% NdPr", attached_scope=False))
        self.assertIsNone(self.native_disclosure("% NdPr", other_table=True))

    def test_selected_non_total_mineral_resource_table_is_bound_by_exact_header(self):
        heading = "Table 1: Example Inferred Mineral Resource estimate"
        header = "Tonnage (Mt)    Ga2O3 (ppm)    TREO (ppm)    NdPr (ppm)"
        sha = "a" * 64
        row = "     7.23           102           538          104"
        position = candidate_numeric_spans(row, 1, 4)[0].locator
        context = {"scope": heading, "statement_id": "selected", "evidence": {"sha256": sha, "page": 1,
                   "url": "https://example.com/original.pdf", "metadata": {"measurement_locator": position,
                   "temporal_decision_id": "b" * 64, "rule": "reviewed-resource-statement-context-v1"}}}
        pin = {"project_id": "example", "sha": sha, "page": 1, "scope": heading, "measurement": position,
               "expected_numeric_columns": 4, "caption": {"line": 1, "text": heading},
               "headers": [{"line": 2, "text": header}]}
        key = "census_complete_oxide_headers_v1"
        project = SimpleNamespace(project_id="example")

        def disclose(printed, intervening="", *, columns=4):
            document = PDFDocument(sha, ("\n".join((heading, printed, intervening, row)),), "native")
            profile = {"schema": key.replace("_", "-"),
                       "records": [{**pin, "expected_numeric_columns": columns, "headers": [{"line": 2, "text": printed}]}]}
            return scoped_oxide_disclosure({"mre_scope": [context]}, SimpleNamespace(document=lambda _: document),
                                           project, {key: profile})

        proof = disclose(header)
        self.assertEqual(proof["quote"], "Tonnage (Mt) Ga2O3 (ppm) TREO (ppm) NdPr (ppm)")
        self.assertEqual(proof["selected_row_locator"], "PDF page 1, line 4")
        self.assertIsNone(disclose(header.replace("NdPr", "Nd₂O₃")))
        self.assertIsNone(disclose(header, "Table 2: Ore Reserve"))
        self.assertIsNone(disclose(header, columns=3))

    def test_zero_count_requires_complete_scoped_review(self):
        fields = "la2o3 ceo2 pr6o11 nd2o3 sm2o3 eu2o3 gd2o3 tb4o7 dy2o3 ho2o3 er2o3 tm2o3 yb2o3 lu2o3 y2o3"
        cells = {f"el_{field}": {"status": "NOT_REPORTED", "status_reason": "SOURCE_NOT_DISCLOSED"}
                 for field in fields.split()}
        cells["elements_reported"] = {"entries": []}
        original = self.native_disclosure("% Nd₂O₃+Pr₆O₁₁")
        value, proof, context = scoped_zero_oxide_count(cells, original)
        self.assertEqual(value, "0/15")
        self.assertEqual(proof["locator"], original["locator"])
        self.assertEqual(context["statement_id"], original["statement_id"])
        self.assertEqual(proof["metadata"]["reviewed_fields"], sorted(set(cells) - {"elements_reported"}))
        self.assertIsNone(scoped_zero_oxide_count(cells, None))
        cells["el_nd2o3"] = {"status": "NEEDS_VERIFICATION", "status_reason": "EVIDENCE_UNBOUND"}
        self.assertIsNone(scoped_zero_oxide_count(cells, original))

    def test_count_distinguishes_combined_headings_from_individual_grades(self):
        species = "la2o3 ceo2 pr6o11 nd2o3 sm2o3 eu2o3 gd2o3 tb4o7 dy2o3 ho2o3 er2o3 tm2o3 yb2o3 lu2o3 y2o3"
        cells = {f"el_{field}": {"status": "NOT_REPORTED", "status_reason": "SOURCE_NOT_DISCLOSED"}
                 for field in species.split()}
        cells["elements_reported"] = {"entries": []}
        cells["el_ceo2"] = {"status": "NEEDS_VERIFICATION", "status_reason": "EVIDENCE_UNBOUND"}
        original = self.native_disclosure("% Nd₂O₃+Pr₆O₁₁")
        self.assertIsNone(scoped_zero_oxide_count(cells, original))
        review = {**original, "combined_only_fields": ("el_ceo2",)}
        value, proof, _ = scoped_zero_oxide_count(cells, review)
        self.assertEqual(value, "0/15")
        self.assertEqual(proof["metadata"]["scope_of_count"], "REVIEWED_TABLE_PANEL")
        self.assertEqual(proof["metadata"]["combined_only_fields"], ["el_ceo2"])
        cells["el_ceo2"]["status"] = "PRESENT"
        self.assertIsNone(scoped_zero_oxide_count(cells, review))

    def test_formal_measurement_anchors_exact_table_review_without_excluding_cerium(self):
        scope = "Table 1: Example Project Mineral Resource"
        heading = "Category    Tonnes    TREO    TREO-CeO2    Sc2O3"
        body = "Inferred    98        890     660          25"
        sha = "a" * 64
        ore, grade, _, _ = candidate_numeric_spans(body, 1, 3)
        original = {"sha256": sha, "page": 1, "url": "https://example.com/source.pdf", "quote": body, "metadata": {}}
        estimate = {"scope": scope, "statement_id": "native", "evidence": {**original, "locator": ore.locator}}
        measurement = {**estimate, "origin": "FORMAL_SELECTION", "raw_value": grade.text, "temporal_decision_id": "time",
                       "evidence": {**original, "locator": grade.locator + "; TREO"}}
        key = "census_complete_oxide_headers_v1"
        pin = {"project_id": "example", "sha": sha, "page": 1, "scope": scope, "measurement_field": "inf_treo_grade",
               "measurement": grade.locator, "expected_numeric_columns": 4, "caption": {"line": 1, "text": scope},
               "headers": [{"line": 2, "text": heading}]}
        project = SimpleNamespace(project_id="example")

        def review(field=measurement, printed=heading):
            doc = PDFDocument(sha, ("\n".join((scope, printed, body)),), "native")
            survey = SimpleNamespace(document=lambda _: doc)
            profile = {key: {"schema": key.replace("_", "-"),
                             "records": [{**pin, "headers": [{"line": 2, "text": printed}]}]}}
            return scoped_oxide_disclosure({"mre_scope": [estimate], "inf_treo_grade": [field]}, survey, project, profile)

        evidence = review()
        self.assertEqual(evidence["pending_oxide_fields"], ("el_ceo2",))
        self.assertEqual(evidence["combined_only_fields"], ("el_ceo2",))
        self.assertEqual(evidence["statement_id"], "native")
        params = ({}, (), True, False, False, None, evidence)
        for key, status in (("el_dy2o3", "NOT_REPORTED"), ("el_ceo2", "NEEDS_VERIFICATION")):
            self.assertEqual(unpopulated_display_status({"id": key, "applicability": "RESOURCE_ESTIMATE"}, *params)[0], status)
        for field in ({**measurement, "scope": "Other deposit"},
                      {**measurement, "statement_id": "Other statement"},
                      {**measurement, "raw_value": "220"},
                      {**measurement, "temporal_decision_id": None}):
            self.assertIsNone(review(field))
        self.assertIsNone(review(printed=heading.replace("Sc2O3", "CeO2")))

    def test_formal_total_in_details_anchors_only_its_original_resource_table(self):
        sha = "a" * 64
        caption = "Table 1: Example Mineral Resource at 2.5% TREO cutoff"
        heading = "Classification     Mt     TREO (%)     TREO (kt)"
        body = "Total             20       3.21          642"
        token = candidate_numeric_spans(body, 1, 3)[-1]
        original = {"sha256": sha, "page": 1, "url": "https://example.com/source.pdf",
                    "quote": " ".join(body.split()), "metadata": {}, "locator": "PDF page 1; Table 1; Total; TREO contained"}
        scope = {"scope": caption, "statement_id": "estimate", "evidence": original}
        detail = {**scope, "origin": "FORMAL_SELECTION", "raw_value": token.text, "temporal_decision_id": "time"}
        pin = {"project_id": "example", "sha": sha, "page": 1, "scope": caption, "measurement_field": "mre_details",
               "measurement": token.locator, "measurement_entry_locator": original["locator"],
               "expected_numeric_columns": 3, "headers": [{"line": 2, "text": heading}]}
        key = "census_complete_oxide_headers_v1"

        def review(items=(detail,), title=caption, trailing=()):
            doc = PDFDocument(sha, ("\n".join((title, heading, body, *trailing)),), "native")
            profile = {key: {"schema": key.replace("_", "-"),
                             "records": [{**pin, "caption": {"line": 1, "text": title}}]}}
            return scoped_oxide_disclosure({"mre_scope": [scope]}, SimpleNamespace(document=lambda _: doc),
                                           SimpleNamespace(project_id="example"), profile, mre_details=items)

        proof = review()
        self.assertEqual((proof["statement_id"], proof["selected_row_locator"]), ("estimate", "PDF page 1, line 3"))
        self.assertIsNone(review(items=({**detail, "origin": "AS_REPORTED_RESOURCE"},)))
        self.assertIsNone(review(items=({**detail, "statement_id": "reserve"},)))
        self.assertIsNone(review(title="Table 1: Example Ore Reserve"))
        self.assertIsNone(review(trailing=(body,)))

    def test_dated_panel_uses_the_exact_same_date_and_complete_classification_band(self):
        sha = "c" * 64
        caption = "Mineral Resource Statement – Example"
        printed_day = "As at 22 September 2026"
        header = "Tonnes (Mt)    TREO (ppm)    Zircon (%)"
        body = "9.842           340           2.40"
        date = {"sha256": sha, "page": 1, "url": "https://example.com/report.pdf",
                "locator": "PDF page 1, line 3", "quote": printed_day + " 1",
                "metadata": {"rule": "census-dated-resource-panel-v1", "temporal_decision_id": "time"}}
        scope = {"scope": caption, "statement_date": "2026-09-22", "statement_id": "", "evidence": date}
        label = f"{caption} {printed_day}"
        anchor = {"text": label, "locator": "PDF page 1, lines 1-2", "physical_page": 1}
        value = candidate_numeric_spans(body, 1, 7)[0]
        row = {"scope": label, "statement_id": "estimate", "statement_date": "2026-09-22", "raw_value": value.text,
               "origin": "AS_REPORTED_RESOURCE", "evidence": {**date, "locator": value.locator,
               "quote": "Inferred 9.842 340 2.40 Resource",
               "metadata": {"estimate_date_anchor": date, "temporal_decision_id": "time",
                            "scope_anchors": [anchor], "classification_band": {"upper": {"text": "Inferred"}}}}}
        pin = {"project_id": "example", "sha": sha, "page": 1, "scope": caption, "measurement_field": "inf_ore_mt",
               "measurement": value.locator, "expected_numeric_columns": 3, "dated_resource_panel": True,
               "caption": {"line": 1, "text": caption}, "headers": [{"line": 4, "text": header}]}
        key = "census_complete_oxide_headers_v1"

        def reviewed(measurement=row, intervening="", lower="Resource"):
            lines = (caption, printed_day, date["quote"], header, intervening, "Inferred", body, lower)
            document = PDFDocument(sha, ("\n".join(lines),), "native")
            inputs = {key: {"schema": key.replace("_", "-"), "records": [pin]}}
            return scoped_oxide_disclosure({"mre_scope": [scope], "inf_ore_mt": [measurement]},
                                           SimpleNamespace(document=lambda _: document),
                                           SimpleNamespace(project_id="example"), inputs)

        proof = reviewed()
        self.assertEqual((proof["scope"], proof["selected_row_locator"]), (label, "PDF page 1, line 7"))
        self.assertIsNone(reviewed({**row, "statement_date": "2025-06-30"}))
        self.assertIsNone(reviewed(intervening="As at 30 June 2025"))
        self.assertIsNone(reviewed(lower="Reserve"))
