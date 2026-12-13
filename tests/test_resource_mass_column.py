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


class IndicatedOnly(unittest.TestCase):
    """A reported Indicated row stays distinct from a calculated M&I total."""

    def setUp(self):
        from au_ree_v3.resource_table_binding import layout_line_spans
        from au_ree_v3.documents import PDFDocument
        self.plain = ["Table 1: 2025 Mineral Resource Estimate", "Resource Category    Tonnes (Mt)    Cu (%)",
                      "Indicated             33             2.1", "Inferred              50             0.8",
                      "Total                 80             1.3", "1. The effective date is 1 May 2025.",
                      "2. The cutoff is 0.7% Cu."]
        self.prose = ("The 2025 MRE is 80 Mt at 1.3% Cu (0.7% cut-off). "
                      "It includes 33 Mt Indicated at 2.1% Cu and 50 Mt Inferred at 0.8% Cu.")
        self.spans = lambda lines, i: layout_line_spans(lines[i-1], 1, i, disjoint=True)
        self.pdf = lambda page, text: PDFDocument("sha", (page, text), "native")
        self.source = {"sha256":"sha", "page":1, "locator":"PDF page 1, line 1",
                       "quote":self.plain[0], "metadata":{"measurement_locator":self.spans(self.plain,5)[1].locator}}
        self.meta = dict(class_label=self.spans(self.plain,4)[0].to_dict(), parent_scope=self.source,
                         ore_heading=self.spans(self.plain,2)[1].to_dict(),
                         selected_cutoff=dict(metadata=dict(cutoff=dict(analyte="Cu", unit="%", amount="0.7")),
                                              quote=self.plain[6]),
                         effective_date_note=dict(quote=self.plain[5]))
        self.witness = dict(self.source, quote="Inferred 50 0.8", metadata=self.meta,
                            locator=self.spans(self.plain,4)[1].locator)

    def result(self, page, prose, **changes):
        document = self.pdf(page, prose)
        parent = entry("Summit", "ESTIMATE_CONTEXT", self.source, scope="Summit", statement_id="statement")
        inferred = entry("50", "AS_REPORTED_RESOURCE", self.witness, scope="Summit", statement_id="statement",
                         category="INFERRED_ONLY", material="WHOLE_ORE", unit="Mt", raw_unit="Mt", statement_date="2025-05-01")
        project = dict(project_id="p", cells=dict(mre_scope=dict(entries=[parent]),
                       inf_ore_mt=dict(entries=[inferred | changes]), mi_ore_mt=dict(entries=[]), mi_treo_kt=dict(entries=[])))
        clock = SimpleNamespace(status="ELIGIBLE", publication_date="2025-07-01", decision_id="t", to_dict=lambda: {})
        survey = SimpleNamespace(document=lambda _: document, pages=lambda _: document.pages)
        return list(class_subtotals(project, {"sha":dict(project_ids=["p"],receipt_sha256="r")}, survey, {"r":clock}, "2025-12-31"))

    def test_require_independent_class_statement_and_retain_unreconciled_total(self):
        page = "\n".join(self.plain)
        [(field, candidate)] = self.result(page, self.prose)
        item = candidate["entry"]
        self.assertEqual((field, item["value"], item["category"], item["origin"]),
                         ("mi_ore_mt", "33", "INDICATED_ONLY", "AS_REPORTED_RESOURCE"))
        detail = item["evidence"]["metadata"]["indicated_class"]
        self.assertFalse(detail["total_reconciled"])
        self.assertEqual(detail["restatement"]["page"], 2)
        for other in ["", self.prose*2, self.prose.replace("2025","2024"), self.prose.replace("33","34"),
                      self.prose.replace("0.7%","0.9%"), self.prose.replace("Cu","Au")]:
            self.assertFalse(self.result(page, other))
        for changes in [dict(scope="other"), dict(category="TOTAL"),dict(statement_id="other"),dict(material="CONCENTRATE"),
                        dict(badges=["OCR_UNCHECKED"]),dict(raw_unit="kt")]:
            self.assertFalse(self.result(page, self.prose, **changes))
        for other in [page.replace("Tonnes (Mt)", "THM (Mt)"), page.replace("33", "35"),
                      page.replace("Indicated", "Measured"), page.replace("2.1","2.2"), page.replace("0.7%", "0.8%")]:
            self.assertFalse(self.result(other, self.prose))

    def test_indicated_group_requires_both_component_balances_and_selected_total(self):
        lines = ["Table 1: Grouped Mineral Resource", "                       Million",
                 "Classification         tonnes     HM %", " Indicated    East      21        6",
                 "              West      12        8", "              Sub-total   33       7",
                 " Inferred     East      32        3", "              West      18        1",
                 "              Sub-total   50       2", "Total Mineral Resource   83       4", "Notes:"]
        span = lambda i: self.spans(lines,i)
        self.source.update(quote=lines[0], metadata={"measurement_locator":span(10)[1].locator})
        group = dict(classification=span(7)[0].to_dict(), components=[span(i)[-2].to_dict() for i in (7,8)],
                     prior_subtotal=span(6)[1].to_dict(), subtotal=span(9)[1].to_dict(),total=span(10)[1].to_dict())
        self.witness.update(quote="Sub-total 50 2", locator=span(9)[1].locator,
                            metadata=dict(classification_group=group, table_panel=dict(start=dict(line=1, physical_page=1,
                                          text=lines[0]), end=dict(line=11))))
        page = "\n".join(lines)
        [(field, candidate)] = self.result(page, "")
        self.assertEqual((field, candidate["entry"]["value"]), ("mi_ore_mt", "33"))
        for old,new in [("Indicated","Measured"),("21","31"),("32","10"),("83","81"),("Million","Mineral")]:
            self.assertFalse(self.result(page.replace(old,new), ""))
        self.source["metadata"]["measurement_locator"] = span(6)[1].locator
        self.assertFalse(self.result(page, ""))
