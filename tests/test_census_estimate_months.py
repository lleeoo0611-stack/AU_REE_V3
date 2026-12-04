"""Display a verified estimate-month label at the precision printed in the source."""

from decimal import Decimal
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from au_ree_v3.census_display_statement_context import reviewed_statement_context
from au_ree_v3.census_estimate_dates import (
    _cited_maiden_table, new_inferred_table_link, reported_estimate_year, reviewed_footer_table_month, reviewed_original_estimate_citation,
    reviewed_original_estimate_year, reviewed_referenced_estimate_date, reviewed_resource_note_date, reviewed_resource_panel_date,
)
from au_ree_v3.documents import PDFDocument


SHA = "a" * 64
CAPTURE = "b" * 64
EDITION = {"sha256": SHA, "receipt_sha256": CAPTURE, "kind": "pdf",
           "final_url": "https://example.org/estimate.pdf", "project_ids": ["AU-00000000000000000000"]}
TEMPORAL = SimpleNamespace(decision_id="eligible", publication_date=None)


class CensusCitedOriginalEstimateTests(unittest.TestCase):
    profile = "census-original-estimate-citations-v1"
    cutoff = "2026-12-01"
    day = "2024-01-24"

    def test_new_estimate_citation_requires_same_table_scope_and_cutoff(self):
        declaration = "Table 1 presents the new JORC 2012 Resource Estimate (JORC 2012) for the Inferred category, applying a >300 ppm TREO cut-off."
        caption = "Table 1 - Example Inferred Mineral Resource Estimate by Blocks (using a >300 ppm TREO cut-off)"
        scope = "The Mineral Resource areas known as Blocks 1and 2 are within Example."
        reference = "Blocks 1 and 2 resource scope"
        cutoff = {"kind": "GRADE", "amount": "300", "unit": "ppm", "analyte": "TREO", "operator": ">"}
        self.assertTrue(new_inferred_table_link(declaration, caption, scope, reference, cutoff))
        for change, arguments in (
            ("reissue", (declaration.replace("the new", "the previously announced"), caption, scope, reference, cutoff)),
            ("nearby table", (declaration, caption.replace("Table 1", "Table 2"), scope, reference, cutoff)),
            ("different block", (declaration, caption, scope.replace("and 2", "and 3"), reference, cutoff)),
            ("different assay basis", (declaration, caption.replace("300 ppm TREO", "300 ppm TREO-CeO2"), scope, reference, cutoff)),
            ("different comparator", (declaration, caption.replace(">300", ">=300"), scope, reference, cutoff)),
        ):
            with self.subTest(change=change):
                self.assertFalse(new_inferred_table_link(*arguments))

    def read(self, *, scope="Example Mineral Resource", title="Quarterly Activities Report for period ended 31 December 2023",
             date="24 January 2024", grade="3.8", category="Inferred", existing_date=False, citation_eligible=True):
        caption = "Table 1: Example Mineral Resource estimate (Inferred)"
        ready_title = "Quarterly Activities Report For the period ended 31 December 2023"
        declaration = "We confirm a new Inferred Mineral Resource of 16.4Mt @ 3.8% Total Heavy Mineral (THM) grade at Example."
        maiden = "The Example maiden Mineral Resource estimate confirms the expected continuity."
        original = PDFDocument(SHA, (f"{ready_title}\n24 January 2024", f"{declaration}\n{maiden}", caption), "original-layout")
        parent = {"scope": caption, "evidence": {"page": 3, "locator": "PDF page 3, line 1", "quote": caption, "sha256": SHA}}
        ore = {**parent, "raw_value": "16.4", "raw_unit": "Mt", "category": "INFERRED_ONLY", "statement_id": "statement"}
        entries = {"mre_scope": [parent], "inf_ore_mt": [ore], "mre_date": ["2023-11-01"] if existing_date else []}
        later = {**EDITION, "sha256": "c" * 64, "receipt_sha256": "d" * 64}
        publication = {role: {"page": page, "locator": f"PDF page {page}, line {line}", "quote": quote}
                       for role, page, line, quote in (("title", 1, 1, ready_title), ("date", 1, 2, "24 January 2024"),
                                                      ("declaration", 2, 1, declaration), ("maiden", 2, 2, maiden), ("caption", 3, 1, caption))}
        record = {"project_id": EDITION["project_ids"][0], "source_sha256": SHA, "capture_sha256": CAPTURE,
                  "scope_reference": "Example", "original": publication,
                  "citation": {"source_sha256": later["sha256"], "capture_sha256": later["receipt_sha256"]}}
        citation = {key: {"page": page, "quote": quote} for key, page, quote in (
            ("scope", 41, scope), ("title", 41, title), ("date", 41, date),
            ("restatement", 16, f"The Company released the Example Mineral Resource estimate (MRE) ({category}) of 16.4Mt @ {grade}% THM grade."))}
        project = SimpleNamespace(project_id=record["project_id"])
        survey = SimpleNamespace(cas=None, document=lambda _: original, research_timezone=ZoneInfo("Asia/Taipei"))
        eligible = SimpleNamespace(status="ELIGIBLE", decision_id="document", cutoff=self.cutoff)
        qualified = {CAPTURE: eligible, later["receipt_sha256"]: eligible if citation_eligible else None}
        date_gate = SimpleNamespace(status="ELIGIBLE", decision_id="estimate", publication_date=self.day,
                                    to_dict=lambda: {"effective_date": None, "historical_date_upper_bound": self.day})
        with patch("au_ree_v3.census_estimate_dates._original_asx_publication", return_value=date_gate), \
             patch("au_ree_v3.census_estimate_dates._cited_publication_rows", return_value=citation):
            return reviewed_original_estimate_citation({self.profile.replace("-", "_"): {"schema": self.profile, "bindings": [record]}},
                project, entries, {SHA: EDITION, later["sha256"]: later}, survey, qualified, self.cutoff)

    def test_cites_the_same_original_and_preserves_the_date_role(self):
        value, proof, fields = self.read()
        self.assertEqual((value, fields["date_basis"], fields["statement_id"]), ("≤ 2024-01-24", "PUBLICATION_UPPER_BOUND", "statement"))
        self.assertIsNone(proof["metadata"]["temporal_decision"]["effective_date"])
        self.assertEqual(proof["metadata"]["issuer_citation"]["metadata"]["date"]["quote"], "24 January 2024")

    def test_refuses_mismatched_registry_or_statement_and_preserves_existing_dates(self):
        for overrides in ({"scope": "Another Mineral Resource"}, {"title": "Annual Report 2023"}, {"date": "25 January 2024"},
                          {"grade": "4.0"}, {"category": "Indicated"}, {"existing_date": True}, {"citation_eligible": False}):
            with self.subTest(overrides=overrides):
                self.assertIsNone(self.read(**overrides))

    def test_direct_maiden_reference_requires_the_named_table_and_unit_columns(self):
        caption = "Table 3: Example Mineral Resource estimate (Inferred)"
        row = "Inferred    192         3.1"
        cases = {"matching": ("Table 3", "(%)", "", True), "wrong table": ("Table 4", "(%)", "", False),
                 "wrong units": ("Table 3", "ppm", "", False), "other table": ("Table 3", "(%)", "Table 4: Ore Reserve", False)}
        pin = {"unit_line": 3, "headers": [{"line": 2, "text": "Material", "unit": "(Mt)"},
                                              {"line": 2, "text": "(THM)", "unit": "(%)"}]}
        for label, (cited_table, units, boundary, expected) in cases.items():
            with self.subTest(label=label):
                text = "\n".join((caption, "            Material    (THM)", f"            (Mt)        {units}", boundary, row))
                original = PDFDocument(SHA, (text,), "original-layout")
                anchors = {"caption": SimpleNamespace(page=1, locator="PDF page 1, line 1", text=caption),
                           "resource_row": SimpleNamespace(page=1, locator="PDF page 1, line 5", text=row),
                           "maiden": SimpleNamespace(text=f"Example Maiden Mineral Resource estimate, {cited_table}.")}
                self.assertEqual(_cited_maiden_table(original, anchors, (Decimal("192"), Decimal("3.1")), pin), expected)


class CensusEstimateMonthTests(unittest.TestCase):
    def test_reported_resource_month_retains_an_abbreviated_year(self):
        project = SimpleNamespace(project_id=EDITION["project_ids"][0])
        temporal = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE", cutoff="2026-12-01")
        entries = {field: [] for field in ("mre_scope", "mre_status", "mre_cutoff", "mre_date")}

        def date_records(*headings):
            anchors = [{"physical_page": 4, "locator": f"PDF page 4, line {i}", "text": heading}
                       for i, heading in enumerate(headings, 1)]
            record = {"physical_page": 4, "display_scope": "Example Project", "caption_anchors": anchors,
                      "variable": "other_reported_quantity", "value_anchor": {"locator": "PDF page 4, line 10"},
                      "display_context": {"material_basis": "WHOLE_ORE"}}
            with patch("au_ree_v3.census_display_statement_context.reviewed_resource_layouts",
                       return_value=[(EDITION, record)]):
                return [(value, proof, fields) for field, value, proof, fields in reviewed_statement_context(
                    entries, {}, project, {SHA: EDITION}, None, {CAPTURE: temporal}) if field == "mre_date"]

        heading = "Mineral Resources as at Dec-17 (1% THM cut-off):"
        (value, proof, fields), = date_records("Example", heading, "Ore Reserves as at Jun-18:")
        self.assertEqual((value, proof["quote"], fields["statement_date"]), ("Dec-17", heading, ""))
        self.assertEqual(fields["date_basis"], "REPORTED_ESTIMATE_MONTH_ABBREVIATED")
        self.assertEqual(proof["metadata"]["date"], {
            "as_reported": "Dec-17", "precision": "MONTH", "calendar_year_resolved": False,
        })
        self.assertEqual(date_records("Ore Reserves as at Jun-18:"), [])
        self.assertEqual(date_records("Mineral Resources published Dec-17:"), [])
        self.assertEqual(date_records("Mineral Resources as at Foo-17:"), [])
        self.assertEqual(date_records(heading, "Mineral Resources as at Aug-22:"), [])

    def test_year_binding_requires_original_scope_and_eligible_exact_edition(self):
        heading = "2026 Example Deposit Mineral Resource estimate"
        project = SimpleNamespace(name="Example Deposit Project", project_id=EDITION["project_ids"][0])
        case = {"project_id": project.project_id, "source_sha256": SHA, "page": 1,
                "scope_name": "Example Deposit", "scope_quotes": [heading]}
        profile = {"schema": "census-estimate-year-bindings-v1", "bindings": [case]}
        survey = SimpleNamespace(document=lambda _: PDFDocument(SHA, (heading,), "native-pdf-layout"))
        temporal = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE", cutoff="2026-12-01")

        def replay(edition, decision=temporal):
            return reviewed_original_estimate_year({"census_estimate_year_bindings_v1": profile}, project,
                                                   edition, survey, {CAPTURE: decision})

        value, proof, fields = replay({SHA: EDITION})
        self.assertEqual((value, proof["quote"], fields["date_basis"]), ("2026", heading, "REPORTED_ESTIMATE_YEAR"))
        self.assertEqual(proof["metadata"]["date"], {"as_reported": "2026", "precision": "YEAR"})
        self.assertNotIn("statement_date", fields)
        self.assertIsNone(replay({"0" * 64: EDITION}))
        self.assertIsNone(replay({SHA: EDITION}, SimpleNamespace(status="CANDIDATE")))
        case["scope_quotes"] = [heading.replace("2026", "2025")]
        self.assertIsNone(replay({SHA: EDITION}))

    def test_explicit_year_is_distinct_from_forecast_and_publication(self):
        cutoff = "2026-12-01"
        table = "Table 3 Global Mineral Resource estimate for the Example Project 2026"
        self.assertEqual(reported_estimate_year(table, cutoff), "2026")
        self.assertIsNone(reported_estimate_year(table.replace("2026", "2027"), cutoff))
        self.assertIsNone(reported_estimate_year("2026 Planned Example Mineral Resource estimate", cutoff))
        self.assertIsNone(reported_estimate_year("2026 Example Ore Reserve estimate", cutoff))
        self.assertIsNone(reported_estimate_year(f"{table} published 2026", cutoff))

    def test_wrapped_panel_date_requires_the_same_statement_page_and_edition(self):
        title = "MINERAL RESOURCE STATEMENT – EXAMPLE"
        proof = {"sha256": SHA, "page": 4, "quote": "As at 22 September 2026 1", "metadata": {
            "rule": "census-dated-resource-panel-v1", "scope_witness": title,
        }}
        date = {"statement_date": "2026-09-22", "date_basis": "ESTIMATE_EFFECTIVE_DATE", "evidence": proof}
        record = {"source_sha256": SHA, "physical_page": 4, "display_scope": f"{title} As at 22 September 2026"}
        self.assertEqual(reviewed_resource_panel_date([date], record, "2026-12-01"), ("2026-09-22", proof))
        for altered in ({"source_sha256": CAPTURE}, {"physical_page": 5},
                        {"display_scope": f"{title} As at 30 June 2025"}):
            self.assertIsNone(reviewed_resource_panel_date([date], {**record, **altered}, "2026-12-01"))
        self.assertIsNone(reviewed_resource_panel_date([date, date], record, "2026-12-01"))
        self.assertIsNone(reviewed_resource_panel_date([date], record, "2026-09-21"))

    def test_table_note_effective_date_uses_original_resource_scope_only(self):
        heading = "Table 3-1: 2026 Mineral Resource estimate"
        total = "Total  220  1.0  2,200"
        date_line = "2. The effective date of the Mineral Resource estimate is 13 May 2026."
        record = {"physical_page": 1, "caption_anchors": [
            {"physical_page": 1, "locator": "PDF page 1, line 1", "text": heading}],
            "row_anchor": {"physical_page": 1, "locator": "PDF page 1, line 3", "text": total}}

        def lookup(note=date_line, *, between="", next_table="", cutoff="2026-12-01"):
            document = PDFDocument(SHA, ("\n".join((heading, between, total, "Notes:", next_table, note)),), "native")
            return reviewed_resource_note_date(document, record, cutoff)

        date, evidence, metadata = lookup()
        self.assertEqual((date, evidence["locator"], evidence["text"]), ("2026-05-13", "PDF page 1, line 6", date_line))
        self.assertEqual(metadata["table_total_locator"], "PDF page 1, line 3")
        self.assertIsNone(lookup(date_line.replace("Mineral Resource estimate", "Ore Reserve")))
        self.assertIsNone(lookup(between="Table 3-2: MRE high-grade subset"))
        self.assertIsNone(lookup(next_table="Table 3-2: MRE high-grade subset"))
        self.assertIsNone(lookup(next_table=date_line.replace("13 May", "14 May")))
        self.assertIsNone(lookup(cutoff="2026-05-12"))

    def test_referenced_publication_requires_the_same_bound_total_and_exact_release_title(self):
        project = SimpleNamespace(project_id=EDITION["project_ids"][0])
        edition = {**EDITION, "sha256": SHA}
        temporal = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE", cutoff="2026-12-01")
        origin = {"sha256": "c" * 64, "final_url": "https://example.org/original.pdf", "receipt_sha256": CAPTURE}
        original_temporal = SimpleNamespace(publication_date="2022-10-11", to_dict=lambda: {"status": "ELIGIBLE"})
        title = "Updated Example Mineral Resource"
        header = "Category M Tonnes % TREO TREO t"
        total = "Total      30       1.00      300,000"
        date_quote = f'The Mineral Resources as of 11 October 2022 (ASX Announcement “{title}”) is reported according to the JORC Code.'
        table_quote = "The current Mineral Resources for the Example Project are as shown in Table 2."
        heading = "Table 2: Total Example Project Mineral Resource, October 2023."
        original_heading = "Table 1: Total Example Project Mineral Resource, October 2022."
        scope = {"scope": "Example Project", "statement_id": "scope", "evidence": {
            "sha256": SHA, "quote": heading, "locator": "PDF page 1, line 1", "metadata": {"temporal_decision_id": "eligible"},
        }}
        pin = {"project_id": project.project_id, "report_sha256": SHA, "reference_page": 2, "date_quote": date_quote,
               "table_reference": table_quote, "report_table": {"page": 1, "heading": heading, "header": header, "total": total},
               "original": {"title": title, "table": {"page": 2, "heading": original_heading, "header": header, "total": total}}}
        inputs = {"census_referenced_estimate_publications_v1": {"schema": "census-referenced-estimate-publications-v1",
                                                                "records": [pin]}}

        def lookup():
            original_table = pin["original"]["table"]
            # The same native header exists in a neighboring table in the later PDF.
            report = PDFDocument(SHA, (f"{heading}\n{header}\n{total}\nTable 3: Other Mineral Resource\n{header}",
                                       f"{pin['date_quote']}\n{pin['table_reference']}"), "native-pdf-layout")
            original = PDFDocument(origin["sha256"], (pin["original"]["title"],
                                   "\n".join(original_table[k] for k in ("heading", "header", "total"))), "native-pdf-layout")
            with patch("au_ree_v3.census_estimate_dates._referenced_original", return_value=(origin, original_temporal, original)):
                return reviewed_referenced_estimate_date(inputs, project, {"mre_scope": [scope]}, {SHA: edition},
                                                         SimpleNamespace(document=lambda _: report), {CAPTURE: temporal},
                                                         ZoneInfo("Asia/Taipei"))

        value, proof, fields = lookup()
        self.assertEqual((value, fields["date_basis"]), ("≤ 2022-10-11", "PUBLICATION_UPPER_BOUND"))
        self.assertEqual(proof["metadata"]["original_resource_release"]["sha256"], origin["sha256"])
        for container, key, change in (
            (pin["original"]["table"], "total", total.replace("300,000", "301,000")),
            (pin["original"], "title", title.replace("Updated", "Historic")),
            (pin, "table_reference", table_quote.replace("Table 2", "Table 3")),
            (pin, "date_quote", date_quote.replace("11 October", "12 October")),
        ):
            before = container[key]
            with self.subTest(key=key):
                container[key] = change
                self.assertIsNone(lookup())
            container[key] = before

    def test_footer_month_requires_a_measurement_in_the_same_registered_panel(self):
        project = SimpleNamespace(name="Example Rare Earths Project", project_id=EDITION["project_ids"][0])
        title = "Example Rare Earth Oxide Mineral Resources - 4/2023"
        footer = "Table 1: Example Mineral Resource Estimation figures"
        marker = {"sha256": SHA, "page": 1, "metadata": {"rule": "census-display-original-facts-v1",
                                                         "temporal_decision_id": "eligible"}}
        item = {"scope": footer, "statement_id": "", "evidence": {**marker, "quote": footer, "locator": "PDF page 1, line 5, columns 1-51"}}

        def lookup(*, caption=title, separator="", source=SHA, cutoff="2026-12-01"):
            lines = (caption, separator, "Indicated   47.6", "", footer)
            measurement = {"scope": footer, "evidence": {**marker, "sha256": source, "locator": "PDF page 1, line 3, columns 13-16"}}
            survey = SimpleNamespace(document=lambda _: PDFDocument(SHA, ("\n".join(lines),), "native-pdf-layout"))
            temporal = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE", cutoff=cutoff)
            return reviewed_footer_table_month({"mre_scope": [item], "mi_ore_mt": [measurement]}, project,
                                              {SHA: EDITION}, survey, {CAPTURE: temporal})

        value, proof, fields = lookup()
        self.assertEqual((value, proof["locator"], fields["date_basis"]), ("2023-04", "PDF page 1, line 1", "REPORTED_ESTIMATE_MONTH"))
        self.assertEqual(proof["metadata"]["date"]["as_reported"], "4/2023")
        self.assertTrue(fields["statement_id"])
        self.assertNotIn("statement_date", fields)
        self.assertIsNone(lookup(caption=title.replace("Example", "Separate")))
        self.assertIsNone(lookup(caption=title.replace("4/2023", "14/2023")))
        self.assertIsNone(lookup(separator="Table 8: Other Mineral Resource"))
        self.assertIsNone(lookup(source=CAPTURE))
        self.assertIsNone(lookup(cutoff="2023-04-13"))

    def test_classified_restatement_requires_the_same_panel_and_publication(self):
        day = "2023-05-01"
        project = SimpleNamespace(project_id=EDITION["project_ids"][0])
        original = {**EDITION, "sha256": "c" * 64, "receipt_sha256": "d" * 64}
        report_heading = "Table 7-1: Example Mineral Resource Estimate – Global (P2O5 ≥ 2.5%)"
        original_heading = "Table 1. Example Mineral Resource Estimate, P2O5≥2.5%"
        title = "Example Resource rises to 50Mt at 0.25% TREO"
        dated = "The updated Mineral Resource Estimate was announced by Example on 1 May 2023 and included both deposits 25."
        unchanged = ("All material assumptions and technical parameters underpinning the estimates in "
                     "that announcement continue to apply and have not materially changed.")
        linkage = "Summaries of the MRE are presented in Table 7-1 and Table 7-2."
        footnote = "25\nASX Announcement 01 May 2023: Example Resource rises to 50Mt 0.25% TREO"
        scope = {"scope": report_heading, "statement_id": "scope", "evidence": {
            "sha256": SHA, "page": 1, "quote": report_heading, "locator": "PDF page 1, line 4, columns 1-71",
            "metadata": {"temporal_decision_id": "eligible"},
        }}
        pin = {"project_id": project.project_id, "report_sha256": SHA, "kind": "CLASSIFIED_GLOBAL_PANEL",
               "report_table": {"page": 1, "heading": report_heading, "header_line": 5, "first_data_line": 8},
               "date_quote": dated, "stability_quote": unchanged, "table_reference": linkage, "release_note": footnote,
               "original": {"source_sha256": original["sha256"], "capture_sha256": original["receipt_sha256"], "title": title,
                            "table": {"page": 2, "heading": original_heading, "header_line": 2, "first_data_line": 4}}}
        inputs = {"census_referenced_estimate_publications_v1": {"schema": "census-referenced-estimate-publications-v1",
                                                                "records": [pin]}}
        validity = SimpleNamespace(status="ELIGIBLE", cutoff="2026-12-01", publication_date="2023-08-22",
                                   decision_id="eligible")

        def rails(*cells):
            return "".join(f"{cell:<18}" for cell in cells).rstrip()

        rows = (rails("Indicated", "10", "3.0", "3000"), rails("Inferred", "40", "4.0", "2350"),
                rails("Total", "50", "3.8", "2480"))
        original_panel = "\n".join((original_heading, rails("COMBINED", "Tonnes", "P2O5", "TREO + Y2O3"),
                                    rails("Classification", "(Mt)", "(%)", "(ppm)"), *rows))
        staged = "\n".join((dated, unchanged, linkage, report_heading, rails("", "Tonnes", "P2O5", "TREO +"),
                            "Classification", rails("", "(Mt)", "(%)", "Y2O3 (ppm)"), *rows, footnote))
        def lookup(panel=original_panel, restatement=staged, eligible="ELIGIBLE"):
            docs = {SHA: PDFDocument(SHA, (restatement,), "native-pdf-layout"),
                    original["sha256"]: PDFDocument(original["sha256"], (title, panel), "native-pdf-layout")}
            timing = SimpleNamespace(status=eligible, publication_date=day, to_dict=lambda: {"effective_date": None})
            with patch("au_ree_v3.census_estimate_dates._original_asx_publication", return_value=timing):
                return reviewed_referenced_estimate_date(inputs, project, {"mre_scope": [scope]},
                    {SHA: EDITION, original["sha256"]: original}, SimpleNamespace(document=docs.get),
                    {CAPTURE: validity}, ZoneInfo("Asia/Taipei"))

        value, proof, fields = lookup()
        self.assertEqual((value, fields["date_basis"]), (f"≤ {day}", "PUBLICATION_UPPER_BOUND"))
        self.assertEqual(proof["metadata"]["original_resource_release"]["sha256"], original["sha256"])
        for source, replacement in (("3000", "3100"), ("(ppm)", "(%)"), ("TREO + Y2O3", "TREO"),
                                    ("COMBINED", "RARE DYKE"), ("Inferred", "Measured")):
            with self.subTest(source=source):
                self.assertIsNone(lookup(panel=original_panel.replace(source, replacement)))
        for source, replacement in (("included both deposits 25.", "included both deposits 26."),
                                    ("and Table 7-2.", "and Table 7-2.\nTable 7-3: Separate Mineral Resource Estimate")):
            with self.subTest(source=source):
                self.assertIsNone(lookup(restatement=staged.replace(source, replacement)))
        self.assertIsNone(lookup(eligible="INELIGIBLE"))
