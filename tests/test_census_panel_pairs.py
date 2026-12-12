"""Controls for display calculations on a single mineral assemblage panel."""

from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_binding_resources import checked_hm_pairs
from au_ree_v3.census_recovery import reopen_locations
from au_ree_v3.census_settlement import _protected_ocr_controls
from au_ree_v3.table_geometry import PositionedText


class HeavyMineralTests(unittest.TestCase):
    def setUp(self):
        self.lines = ["Resource table", "Nd2O3 Pr6O11 Dy2O3 Tb4O7", "% % % %",
                      "Total 0.24 0.013 0.05 0.009", "Percent of THM", "Cut-off 1% THM"]
        self.rows = []
        for y, line in enumerate(self.lines):
            self.rows.append([PositionedText(w, (x, y, x + 0.9, y + 0.8))
                              for x, w in enumerate(line.split(), -int(y == 3))])

        def span(row, text, i=None):
            left = self.lines[row - 1].index(text) if i is None else i
            return dict(physical_page=1, line=row, start_column=left + 1,
                        end_column=left + len(text), text=text)

        self.project = dict(project_id="P", cells={"magnet_reo": {"entries": []}})
        for i, name in enumerate(self.lines[1].split()):
            val = self.lines[3].split()[i + 1]
            x = self.lines[3].index(val) + 1
            meta = dict(cutoff={"amount": "1"}, material={"basis": "HEAVY_MINERAL"},
                        scope_anchor=span(1, self.lines[0]), cutoff_anchor=span(6, self.lines[5]),
                        material_anchor=span(5, self.lines[4]), unit_anchor=span(3, "%", 2 * i),
                        header=span(2, name))
            proof = dict(sha256="h", page=1, quote=self.lines[3], metadata=meta,
                         locator=f"PDF page 1, line 4, columns {x}-{x + len(val) - 1}")
            item = dict(value=val, raw_value=val, unit="%", raw_unit="%", basis=name,
                        material="HEAVY_MINERAL", scope="Area", statement_id="one", category="TOTAL",
                        statement_date="2025-01-01", origin="AS_REPORTED_RESOURCE", evidence=proof)
            self.project["cells"]["el_" + name.lower()] = {"entries": [item]}
        self.tb = self.project["cells"]["el_tb4o7"]["entries"][0]

    def offers(self, clock=True):
        survey = SimpleNamespace(pages=lambda _: ["\n".join(self.lines)], cas=SimpleNamespace(read=lambda _: b""))
        module = "au_ree_v3.census_binding_resources."
        decision = {"temporal_decision_id": "T"} if clock else None
        with patch(module + "display_temporal"), patch(module + "publication_bound", return_value=decision), \
                patch(module + "open_table_geometry") as geo:
            geo.return_value.__enter__.return_value.word_lines.return_value = self.rows
            return list(checked_hm_pairs(self.project, ["ndpr", "hree_dytb"], {"h": {"project_ids": ["P"]}},
                                         survey, {}, "2026-12-01", {}))

    def test_pairs_preserve_original_denominator_and_precision(self):
        ndpr, dytb = self.offers()
        self.assertEqual([ndpr[1], dytb[1]], ["0.253", "0.059"])
        self.assertEqual(ndpr[2]["metadata"]["rounding_interval"], ["0.2475", "0.2585"])
        self.assertEqual(ndpr[3]["badges"], ["CALCULATED"])
        self.assertEqual(dytb[3]["unit"], "%")
        self.assertEqual(dytb[3]["material"], "HEAVY_MINERAL")
        self.assertEqual(len(dytb[2]["metadata"]["physical_columns"]), 4)
        self.assertFalse(self.offers(clock=False))

    def test_mixed_or_ambiguous_input(self):
        for field, value in (("scope", "B"), ("statement_id", "two"), ("material", "ORE"),
                             ("basis", "Tb2O3"), ("unit", "ppm"), ("category", "INFERRED_ONLY"),
                             ("raw_value", "0.09"), ("badges", ["OCR_UNCHECKED"])):
            with self.subTest(field=field), patch.dict(self.tb, {field: value}):
                self.assertFalse(self.offers())
        self.project["cells"]["el_tb4o7"]["entries"].append(deepcopy(self.tb))
        self.assertFalse(self.offers())

    def test_physical_disagreement_and_context(self):
        self.rows.append(self.rows[3])
        self.assertFalse(self.offers())
        self.rows.pop()
        for row in range(6):
            with self.subTest(row=row):
                original, self.lines[row] = self.lines[row], "missing"
                self.assertFalse(self.offers())
                self.lines[row] = original

    def test_linked_cutoff_requires_identical_document(self):
        for cell in self.project["cells"].values():
            for item in cell["entries"]:
                meta = item["evidence"]["metadata"]
                meta.pop("cutoff_anchor")
                witness = dict(source_sha256="h", physical_page=1, quote=self.lines[5])
                meta["roles"] = {"CUTOFF": dict(status="BOUND", value=meta["cutoff"], witnesses=[witness])}
        self.assertEqual(len(self.offers()), 2)
        item = self.project["cells"]["el_nd2o3"]["entries"][0]
        item["evidence"]["metadata"]["roles"]["CUTOFF"]["witnesses"][0]["source_sha256"] = "other"
        self.assertFalse(self.offers())

    def test_positive_controls_cannot_write_or_reuse_a_label(self):
        item = dict(origin="AS_REPORTED_RESOURCE", raw_value="45", raw_unit="Mt",
                    evidence={"sha256": "h", "page": 1})
        project = dict(project_id="P", cells={"mi_ore_mt": dict(status="PRESENT", entries=[item])})
        saved = deepcopy(project)
        text = "Indicated Mineral Resource of 45 Mt of 1200 ppm TREO"
        ocr = SimpleNamespace(records={("h", 1): {"text": text}})
        scope = {"h": {"sha256": "h"}}
        column = dict(row_label="Indicated", column_label="Mt", value="45", page=1,
                      role="ore_mt", unit="Mt", classification="indicated", quote=text)
        tables = {"h": [{"cells": [column]}]}
        self.assertEqual(_protected_ocr_controls(project, scope, tables, ocr, ["mi_ore_mt"]), {})
        recovered = _protected_ocr_controls(project, scope, tables, ocr, [])
        control, = recovered["P", "mi_ore_mt"]["binding_attempts"]
        self.assertEqual(control["physical_column"], column)
        self.assertNotIn("entry", control)
        missing = _protected_ocr_controls(project, scope, {}, ocr, [])
        self.assertNotIn("physical_column", missing["P", "mi_ore_mt"]["binding_attempts"][0])
        self.assertEqual(project, saved)

    def test_self_reopen_only_accepts_the_exact_checkpoint(self):
        board = {"projects": [dict(project_id="P", cells={"ndpr": dict(status="UNKNOWN", status_reason="missing")})]}
        parent = dict(candidate_id="B", inputs={"field_binding_loop": dict(
            baseline_candidate_id="A", positioned_ocr_sha256="packet", location_parent="producer")})
        ledger = dict(terminal_ledger=[dict(project_id="P", column_id="ndpr", state="NOT_IN_SOURCES")],
                      attempts=[dict(project_id="P", column_id="ndpr", before="missing", attempts=["loc"])],
                      additional_attempt_index={})
        with self.assertRaises(ValueError):
            reopen_locations(board, parent, ledger, parent, {**ledger, "changed": True}, "packet")
        reopen_locations(board, parent, ledger, parent, deepcopy(ledger), "packet")
        self.assertEqual(ledger["location_parent"], "producer")
        self.assertEqual(ledger["attempts"][0]["binding_attempts"], [])


def read_panel(file, page, category):
    """Independent reader used by the offline CAS integration check."""
    import pdfplumber
    import re

    with pdfplumber.open(file) as pdf:
        words = pdf.pages[page - 1].extract_words(x_tolerance=1)
    headers = {}
    for term in ("Nd2O3", "Pr6O11", "Dy2O3", "Tb4O7"):
        headers[term], = [w for w in words if w["text"] == term]
    pattern = {"TOTAL": r"total(?:\(\d+\)|\d+)?", "INFERRED_ONLY": "inferred"}[category]
    hits = []
    for label in words:
        if not re.fullmatch(pattern, label["text"], re.I) or label["top"] < max(h["bottom"] for h in headers.values()):
            continue
        row = [w for w in words if abs(w["top"] - label["top"]) < 3.2 and re.fullmatch(r"\d+[.]\d+%?", w["text"])]
        values = {}
        for term, heading in headers.items():
            aligned = [v for v in row if heading["x0"] - 1 <= (v["x0"] + v["x1"]) / 2 <= heading["x1"] + 1]
            if len(aligned) == 1:
                values[term] = aligned[0]["text"].rstrip("%")
        if len(values) == 4:
            hits.append(values)
    match, = hits
    return match


def check_originals(cas, parent, candidate):
    """Check every new pair against independent physical rows and exact fractions."""
    import json
    from fractions import Fraction
    from hashlib import sha256
    from pathlib import Path

    def grid(root):
        board = json.loads((Path(root) / "census.json").read_bytes())
        return {(p["project_id"], f): c for p in board["projects"] for f, c in p["cells"].items()}

    old, new = grid(parent), grid(candidate)
    assert old.keys() == new.keys() and len(old) == 4185
    cases = set()
    pairs = {"ndpr": ("Nd2O3", "Pr6O11"), "hree_dytb": ("Dy2O3", "Tb4O7")}
    for key, cell in new.items():
        if cell == old[key]:
            continue
        assert old[key]["status"] not in {"PRESENT", "NOT_APPLICABLE"} and cell["status"] == "PRESENT"
        item, = cell["entries"]
        assert item["origin"] == "DISPLAY_DERIVATION" and "CALCULATED" in item["badges"]
        assert item["unit"] == "%" and item["material"].startswith("HEAVY_MINERAL")
        proof = item["evidence"]
        document = Path(cas) / "objects" / proof["sha256"]
        assert sha256(document.read_bytes()).hexdigest() == proof["sha256"]
        raw = read_panel(document, proof["page"], item["category"])
        terms = pairs[key[1]]
        point = sum(Fraction(raw[t]) for t in terms)
        radius = sum(Fraction(1, 2 * 10 ** len(raw[t].split(".")[1])) for t in terms)
        assert Fraction(item["value"]) == point
        assert list(map(Fraction, proof["metadata"]["rounding_interval"])) == [point - radius, point + radius]
        cases.add(key)
    assert cases
    print(f"Checked {len(cases)} cells from {len({p for p, _ in cases})} projects")


if __name__ == "__main__":
    import sys

    if not __debug__:
        raise RuntimeError("Oracle requires assertions")
    check_originals(*sys.argv[1:])
