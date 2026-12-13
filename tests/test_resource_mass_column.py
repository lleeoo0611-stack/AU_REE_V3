"""Synthetic controls for native column binding and edition scope."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_class_lanes import class_subtotals
from au_ree_v3.census_display_standard import entry


TITLE = "Table 1: Summit Mineral Resource Estimate"
BODY = """Category    Material      In situ HM
            Tonnes1       HM
            (Mt)          (Mt)
Measured     5.9           2.5
Indicated   26.3           7.6
Inferred     4.5           1.2
Total       36.8          11.3"""
PAGE = TITLE + "\n" + BODY


def offers(text=PAGE, *, change=None, source=None, peer=None, date="2025-06-30"):
    clock = SimpleNamespace(status="ELIGIBLE", publication_date=date, decision_id="check",
                            to_dict=lambda: {"status": "ELIGIBLE"})
    proof = dict(sha256="sha", page=1, quote=TITLE, locator="caption", metadata={"cutoff":{"amount":"3.0"}})
    anchor = entry("Summit", "AS_REPORTED_RESOURCE", proof, scope="Summit", statement_id="chosen")
    row = dict(proof, quote="Inferred 4.5 1.2", metadata={"cutoff":{"amount":"3.0","operator":""}})
    inferred = entry("4.5", "AS_REPORTED_RESOURCE", row | (source or {}), unit="Mt", raw_unit="Mt",
                     scope=TITLE, statement_id="original", category="INFERRED_ONLY", material="WHOLE_ORE")
    project = dict(project_id="project", cells=dict(
        mre_scope=dict(entries=[anchor] + ([peer] if peer else [])),
        inf_ore_mt=dict(entries=[inferred | (change or {})]), mi_ore_mt=dict(entries=[]), mi_treo_kt=dict(entries=[])))
    scope = dict(sha=dict(project_ids=["project"], receipt_sha256="capture"))
    return list(class_subtotals(project, scope, SimpleNamespace(pages=lambda _: [text]), {"capture": clock}, "2026-01-01"))


class MassColumn(unittest.TestCase):
    def test_split_header_and_rounded_total(self):
        [(field, proposal)] = offers(PAGE + "\nTable 2: Other Ore Reserve\nMeasured 5.9 2.5")
        item = proposal["entry"]
        self.assertEqual((field, item["value"], item["unit"]), ("mi_ore_mt", "32.2", "Mt"))
        meta = item["evidence"]["metadata"]
        self.assertEqual(meta["rounding_interval"], ["32.10", "32.30"])
        lane = meta["mass_column"]
        self.assertEqual((lane["caption"], lane["witness_statement_id"]), (TITLE, "original"))
        self.assertEqual([x["text"] for x in lane["values"]], ["5.9","26.3","4.5","36.8"])
        self.assertEqual(lane["unit"]["start_column"], 13)
        self.assertEqual([x["text"] for x in lane["labels"]], ["Material", "Tonnes1"])

    def test_multiple_domains_require_overall_class_block(self):
        domain = BODY.replace("4.5", "4.6").replace("Total", "Subtotal")
        self.assertFalse(offers(TITLE + "\n" + domain + "\nWest\n" + BODY))
        overall = TITLE + "\n" + domain + "\nTotal\n" + "\n".join(BODY.splitlines()[3:])
        self.assertEqual(len(offers(overall)), 1)

    def test_wrong_rail_statement_or_precision_cannot_supply_operands(self):
        for page in [PAGE.replace("Tonnes1", "HM"), PAGE.replace("Material", "Density"),
                     PAGE.replace("(Mt)", "(kt)", 1), PAGE.replace("36.8", "37.0"),
                     PAGE.replace("26.3", "  26.3".rjust(12)), PAGE + "\n" + PAGE,
                     PAGE.replace("Measured", "Table 2: East\nMeasured"),
                     PAGE.replace("1.2", "1.1"), PAGE.replace("Summit", "Summit East")]:
            with self.subTest(page=page):
                self.assertFalse(offers(page))
        for change in [dict(raw_unit="kt"), dict(scope="Summit South"), dict(material="CONCENTRATE"),
                       dict(category="INDICATED_ONLY"), dict(badges=["OCR_UNCHECKED"])]:
            self.assertFalse(offers(change=change))
        for source in [dict(page=2), dict(sha256="other"), dict(metadata={"cutoff":{"amount":"3.1"}})]:
            self.assertFalse(offers(source=source))
        self.assertFalse(offers(date="2026-01-02"))
        self.assertFalse(offers(peer={"evidence":{"sha256":"other"}}))
