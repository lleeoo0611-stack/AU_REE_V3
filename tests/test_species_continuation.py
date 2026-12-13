"""Cross-page joins must be recoverable from both printed panels and the temporal gate."""

import unittest
from types import SimpleNamespace

from au_ree_v3.census_species_match import match_species
from au_ree_v3.resource_column_map import resource_tables

SHA = "a" * 64
FIELD = "el_nd2o3"
TITLE = "Table 4: East Mineral Resource as at 31 March 2025 at 500 ppm TREO cut-off"


def panel(number, title, *, masses=("6", "4", "10"), analyte="Nd2O3", grade="120"):
    rows = [
        [title],
        ["Category", "Tonnes", analyte],
        ["", "Mt", "ppm"],
        ["Indicated", masses[0], "100"],
        ["Inferred", masses[1], "150"],
        ["Total", masses[2], grade],
    ]
    words = [
        (x * 80, y * 14, x * 80 + 30, y * 14 + 8, value)
        for y, row in enumerate(rows)
        for x, value in enumerate(row)
        if value
    ]
    return number, "\n".join(" ".join(row) for row in rows), words


def evaluate(*tests, date="2025-03-31", published="2025-09-02", material="WHOLE_ORE",
             anchor=TITLE, document=SHA):
    source = panel(1, anchor, analyte="TREO")
    pages = {n: text for n, text, _ in [source, *tests]}
    inventory = {SHA: list(resource_tables(SHA, [(n, words) for n, _, words in [source, *tests]]))}
    edition = {"receipt_sha256": "receipt", "url": "https://example.org/report", "project_ids": ["id"]}
    selected = dict(statement_id="original", scope=anchor, statement_date=date, material=material,
                    evidence=dict(sha256=SHA, page=1, quote=anchor))
    project = {"project_id": "id", "cells": {"mre_scope": {"entries": [selected]}}}
    survey = SimpleNamespace(pages=lambda h: [pages.get(i, "") for i in range(1, max(pages) + 1)])
    temporal = SimpleNamespace(status="ELIGIBLE", publication_date=published, decision_id="timer",
                               to_dict=lambda: dict(status="ELIGIBLE"))
    review = {"species_pages": {FIELD: [[document, n, "hit"] for n, _, _ in tests]}}
    result = list(match_species(project, {FIELD}, review, inventory, {SHA: edition},
                                survey, {"receipt": temporal}, "2026-11-30"))
    return result, review["species_review"][FIELD]


class ContinuationTests(unittest.TestCase):
    def test_link_replays_both_quotes_and_positioned_cell(self):
        for title in [TITLE + " (continued)", TITLE.replace("4:", "4 (continued):")]:
            result, review = evaluate(panel(2, title))
            self.assertEqual(len(result), 1, review)
            offer = result[0][1]
            entry = offer["entry"]
            self.assertEqual((entry["statement_id"], entry["raw_value"], entry["unit"]),
                             ("original", "120", "ppm"))
            self.assertEqual(offer["quote"], "Total 10 120")
            self.assertEqual(offer["temporal_decision_id"], "timer")
            evidence = entry["evidence"]["metadata"]
            self.assertEqual(evidence["statement_anchor"]["quote"], TITLE)
            link = evidence["statement_link"]
            self.assertEqual((link["anchor_page"], link["target_page"]), (1, 2))
            self.assertEqual(link["target_caption"], title)
            self.assertEqual(link["result"], "numbered_continuation")
            self.assertEqual(evidence["column_binding"]["bbox"], [160, 70, 190, 78])

    def test_nonadjacent_reprint_requires_exact_date_cutoff_and_class_partition(self):
        title = TITLE.replace("4:", "9:")
        result, review = evaluate(panel(6, title))
        self.assertEqual(len(result), 1, review)
        self.assertEqual(result[0][1]["metadata"]["statement_link"]["result"], "dated_reprint")
        for different in ("East", "2025", "500 ppm", "TREO"):
            self.assertFalse(evaluate(panel(6, title.replace(different, "West")))[0])
        self.assertFalse(evaluate(panel(6, title, masses=("4", "6", "10")))[0])
        self.assertFalse(evaluate(panel(6, title), date="2023-02-01")[0])

    def test_non_authoritative_pages(self):
        title = TITLE + " (continued)"
        for suspect in [
            panel(3, title), panel(2, title.replace("East", "West")),
            panel(2, title.replace("4:", "8:")), panel(2, title, masses=("4", "6", "10")),
            panel(2, title.replace("2025", "2024")), panel(2, title.replace("500", "400")),
            panel(2, title.replace("Resource", "Reserve")), panel(2, title, grade="<50"),
            panel(2, title, analyte="Nd2O3+Pr6O11"), panel(2, title, masses=("4", "5", "29")),
        ]:
            with self.subTest(page=suspect[:2]):
                self.assertFalse(evaluate(suspect)[0])
        for options in (dict(date="2025-03-30"), dict(published="2027-01-01"), dict(material="CONCENTRATE"), dict(document="b" * 64)):
            self.assertFalse(evaluate(panel(2, title), **options)[0])

    def test_forged_column_or_formula_cannot_inherit_a_total(self):
        number, original, words = panel(2, TITLE + " (continued)")
        for altered in ("TREO", "Nd2O3 + Pr6O11", "Nd2O3 % of TREO", "Nd2O3\nTable 7: Peer"):
            result, review = evaluate((number, original.replace("Nd2O3", altered), words))
            self.assertFalse(result)
            self.assertEqual(review["pages"][0]["result"], "column_or_material_unbound")

    def test_conflicting_sources_cannot_compete_by_file_order(self):
        result, review = evaluate(panel(2, TITLE + " (continued)"),
                                  panel(5, TITLE.replace("4:", "9:"), grade="142"))
        self.assertFalse(result)
        self.assertTrue(review["conflict"])
        self.assertEqual(review["alternatives"], 2)
