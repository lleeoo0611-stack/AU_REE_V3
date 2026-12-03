"""Display readback must preserve the original row, purpose, and scope."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import os
import unittest
from unittest.mock import patch

from au_ree_v3.census_display_evidence import open_inputs, tenement_references
from au_ree_v3.census_display_statement_context import (
    reviewed_ore_oxide_percent_facts, reviewed_statement_context, source_bound_statement_context,
)
from au_ree_v3.census_estimate_dates import display_estimate_dates, reviewed_archive_date
from au_ree_v3.census_heavy_mineral_context import heavy_mineral_context
from au_ree_v3.census_display_oxide_geometry import _screened_fraction_oxides, _trailing_caption_oxides, coordinate_oxide_facts
from au_ree_v3.census_display_recovery import (
    alternative_study_facts, classified_native_row, continued_oxide_cells, government_title_readback, inferred_mass_companion, issuer_backmatter_websites, issuer_websites, native_statement_scope,
    planned_production_dates, recovered_display_editions, resource_subpanel, select_readback_items, shared_issuer_websites, stacked_inferred_area,
    supplemental_forecasts,
)
from au_ree_v3.census_public_disclosures import (
    SCHEMA, archived_rns_indicated_resource, archived_rns_issuer_sites, archived_rns_tenements, archived_rns_witness,
    supplemental_display_editions,
)
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.contracts.temporal import TemporalEvidence
from au_ree_v3.documents import DocumentError, PDFDocument
from au_ree_v3.native_table_discovery import discover_page_rows
from au_ree_v3.registry import load_profile, load_registry
from au_ree_v3.resource_attribute_geometry import _direct_magnet_records, _physical_panel_geometry, heavy_mineral_oxide_facts, transposed_oxide_facts
from au_ree_v3.resource_statement_qualifiers import bind_statement_qualifiers, resource_area_caption_cutoff
from au_ree_v3.resource_table_binding import Span
from au_ree_v3.table_geometry import GeometryCell, GeometryRow, PositionedText


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/research_profiles"
SHA = "a" * 64
CAPTURE = "b" * 64


class ReviewedOreOxideTests(unittest.TestCase):
    def test_requires_an_exact_whole_ore_row_and_literal_oxide_grade(self):
        edition = {"sha256": SHA, "receipt_sha256": CAPTURE}
        scope = "Table 1: Example Project Mineral Resource"
        row = {"physical_page": 1, "locator": "PDF page 1, line 3", "text": "Total 40 0.20 0.11"}
        value = {"text": "0.20", "locator": "PDF page 1, line 3, columns 20-23"}
        record = {"source_sha256": SHA, "variable": "grade", "chemical_basis": "TREO", "native_unit": "%",
                  "display_context": {"material_basis": "WHOLE_ORE"}, "display_scope": scope,
                  "row_anchor": row, "value_anchor": value, "candidate_id": "layout-review", "caption_anchors": ()}
        fact = {"origin": "AS_REPORTED_RESOURCE", "basis": "TREO", "raw_unit": "%", "raw_value": "0.20",
                "statement_id": "resource-row", "scope": scope, "category": "INFERRED_ONLY", "statement_date": "",
                "evidence": {**row, "sha256": SHA, "page": 1, "quote": row["text"], "locator": value["locator"],
                             "metadata": {"temporal_decision_id": "decision"}}}
        for header, material, fact_locator, allowed in (
            ("% Y2O3", "WHOLE_ORE", value["locator"], True),
            ("Y2O3 % of TREO", "WHOLE_ORE", value["locator"], False),
            ("% Y2O3", "CONCENTRATE", value["locator"], False),
            ("% Y2O3", "WHOLE_ORE", "PDF page 1, line 5, columns 20-23", False),
        ):
            with self.subTest(header=header, material=material, fact_locator=fact_locator):
                record["display_context"]["material_basis"] = material
                fact["evidence"]["locator"] = fact_locator
                part = SimpleNamespace(chemical_basis="Y2O3", variable="y2o3_ppm", unit="%",
                                       header=Span(1, 2, 32, 41, header), value=Span(1, 3, 33, 36, "0.11"),
                                       raw_rounding_interval=("0.105", "0.115"))
                native = SimpleNamespace(physical_page=1, row_line=3, cells=(part,))
                survey = SimpleNamespace(document=lambda _: object(), native_rows=lambda *args, **kwargs: (native,))
                with patch("au_ree_v3.census_display_statement_context.reviewed_resource_layouts",
                           return_value=((edition, record),)):
                    found = list(reviewed_ore_oxide_percent_facts(
                        {"inf_treo_grade": [fact]}, {}, None, {}, survey, {CAPTURE: SimpleNamespace(status="ELIGIBLE")}))
                self.assertEqual(bool(found), allowed)
                if found:
                    (field, number, proof, cells), = found
                    self.assertEqual((field, number, cells["unit"], cells["material"]), ("el_y2o3", "0.11", "%", "WHOLE_ORE"))
                    self.assertEqual(proof["metadata"]["reviewed_material_witness"]["candidate_id"], "layout-review")


class ArchivedRNSDisplayTests(unittest.TestCase):
    def document(self, *lines):
        return SimpleNamespace(fragments=tuple(SimpleNamespace(text=line, locator=f"fragment {i}")
                                              for i, line in enumerate(lines, 1)))

    def test_exchange_date_requires_matching_number_date_issuer_and_scope(self):
        exchange = self.document("RNS Number", "4065A", "Released On", "07:00:10 26 October 2026", "Source", "RNS")
        parts = ("RNS Number : 4065A", "Example Resources plc", "26 October 2026", "Fennel Rare Earth Project")
        project = SimpleNamespace(name="Fennel Rare Earths Project", developer="Example Resources PLC")
        witness = archived_rns_witness(exchange, self.document(*parts), project)
        self.assertEqual((witness["day"], witness["rns_number"], witness["locator"]), ("2026-10-26", "4065A", "fragment 4"))
        for i, replacement in enumerate(("RNS Number : 7182B", "Other Resources Plc", "27 October 2026", "Other Project")):
            with self.subTest(replacement=replacement):
                self.assertIsNone(archived_rns_witness(exchange, self.document(*parts[:i], replacement, *parts[i + 1:]), project))

    def test_tenure_only_reads_located_deposits_inside_jorc_section(self):
        heading = "Mineral tenement and land tenure status"
        clause = "First Hill is located on EL7074 and Second Hill is located on EL6742."
        article = self.document(heading, clause, "A royalty includes EL7075.", "Exploration done by other parties",
                                "Another Hill is located on EL1234.")
        self.assertEqual([(r["deposit"], r["title"]) for r in archived_rns_tenements(article)],
                         [("First Hill", "EL7074"), ("Second Hill", "EL6742")])
        self.assertEqual(archived_rns_tenements(self.document(heading, clause)), [])

    def test_investor_site_requires_explicit_issuer_link_introduction(self):
        link = "https://investors.example.com/"
        article = self.document(link, "Navigate to our Interactive Investor hub here:", link,
                                "Social media", "https://investors.another.example/",
                                "Our investor hub here:", f"{link}auth/signup")
        self.assertEqual([r["locator"] for r in archived_rns_issuer_sites(article)], ["fragment 3"])

    def test_indicated_total_retains_classification_and_distinct_mining_method_cutoffs(self):
        project = SimpleNamespace(name="Fennel Rare Earths Project")
        classes = "The Fennel Rare Earth Mineral Resource has been classified as Indicated and Inferred in accordance with the JORC Code (2012 Edition)."
        reported = "Indicated Mineral Resource of 60 Mt at 572 ppm TREO representing 40% of the total inventory"
        methods = ("The Mineral Resource is reported above a 200 ppm TREO-Ce for open pit method of mining and value "
                   "of REO in individual operation ISR cell for covering of processing cost with zero profit cut-off.")
        resource = archived_rns_indicated_resource(self.document(reported, classes, methods, classes), project)
        self.assertEqual((resource["mass"], resource["grade"]), ("60", "572"))
        self.assertEqual(resource["mining_methods"]["quote"], methods)
        for declined in (self.document(reported, classes, classes.replace("Indicated and Inferred", "Measured, Indicated and Inferred"), methods),
                         self.document(reported, classes, reported.replace("60 Mt", "70 Mt"), methods),
                         self.document(reported, classes.replace("Fennel", "Other"), methods),
                         self.document(reported, classes)):
            self.assertIsNone(archived_rns_indicated_resource(declined, project))


class RestoredDisclosureDateTests(unittest.TestCase):
    def test_capture_proof_alone_does_not_mask_independent_publisher_date(self):
        edition = {"receipt_sha256": "d" * 64, "sha256": SHA, "kind": "pdf", "publication_date": None}
        restored = {"receipt_sha256": CAPTURE, "acquired_at": "2026-12-02T01:00:00+00:00"}
        proof = TemporalEvidence(SHA, "PUBLISHER_EDITION_RECORD", "2026-07-31", f"sha256:{CAPTURE}", CAPTURE)
        cas = SimpleNamespace(path=lambda _: SimpleNamespace(is_file=lambda: True))
        with patch("au_ree_v3.census_display_recovery.restored_display_edition", return_value=(restored, (proof,))) as read:
            editions = {"project": [edition]}
            survey = SimpleNamespace(cas=cas)
            qualified = {edition["receipt_sha256"]: SimpleNamespace(status="ELIGIBLE", publication_date=None)}
            accepted = recovered_display_editions(editions, survey, None, "2026-12-01", qualified, (CAPTURE,))
            _, decision = accepted[edition["receipt_sha256"]]
            self.assertEqual(decision.publication_date, "2026-07-31")
            edition["publication_date"] = "2026-07-30"
            self.assertEqual(recovered_display_editions(editions, survey, None, "2026-12-01", qualified, (CAPTURE,)), {})
            qualified[edition["receipt_sha256"]].publication_date = "2026-07-31"
            self.assertEqual(recovered_display_editions(editions, survey, None, "2026-12-01", qualified, (CAPTURE,)), {})
            self.assertEqual(read.call_count, 2)

    def test_identical_oxide_display_uses_witness_with_bound_publication_date(self):
        cell = {"value": "257", "unit": "ppm", "basis": "CeO2", "category": "TOTAL", "scope": "Global mineral resource"}
        dated = {**cell, "evidence": {"sha256": "a" * 64, "published_at": "2026-06-25"}}
        undated = {**cell, "evidence": {"sha256": "f" * 64, "published_at": ""}}
        self.assertEqual(select_readback_items("el_ceo2", (undated, dated)), (dated,))
        self.assertEqual(select_readback_items("el_ceo2", (dated, undated)), (dated,))


EDITION = {"sha256": SHA, "receipt_sha256": CAPTURE, "final_url": "https://issuer.example/original.pdf",
           "project_ids": ["AU-00000000000000000000"]}
TEMPORAL = SimpleNamespace(publication_date="2025-02-01", decision_id="f" * 64)


class CensusDisplayReadbackTests(unittest.TestCase):
    def test_total_does_not_hide_classified_rows_in_the_display_scan(self):
        text = "\n".join((
            "Table 1 Example Mineral Resource Estimate", "",
            "Classification        Tonnage (Mt)       TREO (ppm)",
            "Inferred              10                 900",
            "Total                 28                 975",
        ))
        doc = PDFDocument(SHA, (text,), "synthetic")
        narrow = discover_page_rows(doc, page=1)
        expanded = discover_page_rows(doc, page=1, include_classified=True)
        self.assertEqual([row.row_line for row in narrow], [5])
        self.assertEqual([row.row_line for row in expanded], [4, 5])
        self.assertEqual([cell.value.text for cell in expanded[0].cells], ["10", "900"])

    def test_explicit_m_and_i_is_a_classified_display_row(self):
        text = "\n".join((
            "Table 1 Example Mineral Resource Estimate", "",
            "Classification        Tonnage (Mt)       TREO (ppm)",
            "Measured & Indicated  18                 1000",
            "Indicated & Inferred  22                 925",
            "Total                 28                 975",
        ))
        doc = PDFDocument(SHA, (text,), "synthetic")
        narrow = discover_page_rows(doc, page=1)
        classified = discover_page_rows(doc, page=1, include_classified=True)
        self.assertEqual([row.row_line for row in narrow], [6])
        self.assertEqual([row.row_line for row in classified], [4, 6])
        self.assertEqual(classified_native_row(text.splitlines()[3], 1, 4), ("MEASURED_INDICATED_TOTAL", "mi"))
        self.assertIsNone(classified_native_row(text.splitlines()[4], 1, 5))
        self.assertEqual(classified_native_row("Total Inferred   28   975", 1, 6), ("INFERRED_ONLY", "inf"))

    def test_issuer_site_requires_the_named_issuer_on_the_same_page(self):
        entity = SimpleNamespace(developer="Example Metals Limited")
        def facts(*pages):
            return list(issuer_websites(entity, EDITION, SimpleNamespace(pages=lambda _: pages), TEMPORAL))
        self.assertFalse(facts("Example Metals Ltd", "www.examplemetals.com.au"))
        self.assertFalse(facts("Example Metals Ltd\nwww.asx.com.au"))
        url, proof = facts("Example Metals Ltd\nWebsite: www.examplemetals.com.au")[0]
        self.assertEqual(url, "https://www.examplemetals.com.au")
        self.assertEqual(proof["quote"], "Website: www.examplemetals.com.au")

    def test_corporate_site_reuse_requires_same_registry_issuer_and_ticker(self):
        native = {"value": "https://www.examplemetals.com.au", "origin": "ORIGINAL_ISSUER_REFERENCE",
                  "evidence": {"metadata": {}}}
        projects = {key: {"cells": {"issuer_website": {"entries": [native] if key == "source" else []}}}
                    for key in ("source", "matched", "unmatched")}
        registry = {key: SimpleNamespace(developer="Example Metals Limited", listing_code=code)
                    for key, code in (("source", "EXM"), ("matched", "EXM"), ("unmatched", "OTHER"))}
        (pid, item), = shared_issuer_websites(projects, registry, SHA)
        self.assertEqual(pid, "matched")
        self.assertEqual(item["evidence"]["metadata"]["issuer_reference_project_id"], "source")

    def test_issuer_backmatter_requires_an_eligible_edition_and_corporate_reference(self):
        entity = SimpleNamespace(developer="Example Metals Limited")
        survey = SimpleNamespace(pages=lambda _: ("cover", "second", "third", "Example Metals Ltd\n"
                                 "Study appendix https://examplemetals.com.au/source.pdf\n"
                                 "The Company's website is www.examplemetals.com.au."))
        temporal = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE")
        editions = {SHA: EDITION}
        (url, proof), = issuer_backmatter_websites(entity, editions, survey, {CAPTURE: temporal})
        self.assertEqual((url, proof["page"], proof["locator"]),
                         ("https://www.examplemetals.com.au", 4, "PDF page 4, line 3"))
        self.assertEqual(proof["metadata"]["temporal_decision_id"], temporal.decision_id)
        temporal.status = "INELIGIBLE"
        self.assertFalse(tuple(issuer_backmatter_websites(entity, editions, survey, {CAPTURE: temporal})))

    def test_title_links_replay_the_literal_project_clause_and_narrow_title(self):
        day = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE")

        def facts(name, text):
            document = PDFDocument(SHA, (text,), "synthetic")
            survey = SimpleNamespace(document=lambda _: document, pages=lambda _: document.pages)
            return tuple(tenement_references(SimpleNamespace(name=name), {SHA: EDITION}, survey, {CAPTURE: day}))

        titles = facts("Example Rare Earth Project", "Example Project comprises two adjacent granted exploration licences\n"
                       "EL33101 and EL33194 that together cover 255 km2")
        self.assertEqual([name for name, _ in titles], ["EL33101", "EL33194"])
        self.assertEqual(titles[0][1]["locator"], "PDF page 1, lines 1-2")
        self.assertEqual(titles[0][1]["metadata"]["temporal_decision_id"], day.decision_id)
        self.assertFalse(facts("Example Project", "Another project is southwest of Example Project and is located on\n"
                               "mining lease ML1724"))
        scoped = facts("Example Project — MIN5532 resource scope", "Example Project tenements comprise\nMIN5532 and RL2002")
        self.assertEqual([name for name, _ in scoped], ["MIN5532"])
        self.assertFalse(facts("Example Project — North resource scope", "Example Project (EL33101)"))

        boundaries = facts("Example Project", "West Example Deposit is located predominantly within tenement ML1736 while the\n"
                           "northern and southern extremities extend in to EL7450.")
        self.assertEqual([title for title, _ in boundaries], ["ML1736", "EL7450"])
        self.assertTrue(boundaries[0][1]["quote"].startswith("West Example Deposit"))
        hosting = facts("Example Rare Earths Project", "The separate area is adjacent to\n"
                        "EL8420 which hosts the Example Rare Earths Project.")
        self.assertEqual([title for title, _ in hosting], ["EL8420"])
        self.assertFalse(facts("Example Rare Earths Project", "EL8420 may host the Example Project."))

    def test_title_schedule_binds_exact_jurisdiction_and_scoped_date(self):
        pattern = "Summary of Tenements for Quarter Ended {day} (ASX Listing Rule 5.3.3)"
        headers = "Location        Project Name        Tenement NTenement Name     Registered Owner¹   % Interest  Status"
        native = "\n".join((pattern.format(day="31 October 2026"), "", headers,
                            "South Australia   Example    ML6498  Site     Owner  100   Current",
                            "South Australia   Example    MC3828  Site     Owner  100   Current",
                            "South Australia   Example    MPL158  Site     Owner  100   Current",
                            "Western Australia   Example   ML9988  Site    Owner  100   Current",
                            "South Australia   Example    ML6499  Site     Owner  100   Pending"))

        def facts(body=native, cutoff="2026-12-01", name="Example Project"):
            document = PDFDocument(SHA, (body,), "synthetic")
            survey = SimpleNamespace(document=lambda _: document, pages=lambda _: document.pages)
            temporal = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE", cutoff=cutoff)
            return list(tenement_references(SimpleNamespace(name=name, listing_code="EXM"), {SHA: EDITION}, survey, {CAPTURE: temporal},
                                            state_names={"South Australia"}))

        titles = facts()
        self.assertEqual([key for key, _ in titles], ["ML6498", "MC3828", "MPL158"])
        self.assertEqual(titles[0][1]["metadata"]["schedule_date"], "2026-10-31")
        title, proof = titles[0]
        old = {"value": title, "statement_date": "2026-04-30", "evidence": proof}
        new = {**old, "statement_date": "2026-10-31"}
        self.assertEqual(select_readback_items("tenements", [old, new]), (new,))
        self.assertFalse(facts(cutoff="2026-10-30"))
        self.assertFalse(facts(body=native.replace("Project Name", "Location Name")))
        self.assertFalse(facts(name="Example Project — North resource scope"))

    def test_filed_annual_title_schedule_uses_the_appendix_as_of_date(self):
        cover = "Financial statements for the year ended 30 June 2023"
        appendix = "ASX ADDITIONAL INFORMATION\nThe information is current as at 15 September 2023."
        register = "\n".join(("ASX ADDITIONAL INFORMATION", "(g) Schedule of interests in mining tenements",
                              "Location         Tenement            Percentage held / earning*", "WEST AUSTRALIA",
                              "E70/5603 – Roe             Example            EXM 100% - Granted",
                              "E70/5604 – Roe             Example            ZZ 100% - Granted",
                              "E70/5605 – Roe             Example            EXM 100% - Pending",
                              "E70/5606 – Roe             Other              EXM 100% - Granted",
                              "South Australia", "E70/5607 – Roe             Example            EXM 100% - Granted"))
        temporal = SimpleNamespace(**{**vars(TEMPORAL), "publication_date": "2023-09-29"}, cutoff="2026-12-01", status="ELIGIBLE")

        def facts(title_page=appendix, table=register, name="Example Project — EXM"):
            document = PDFDocument(SHA, (cover, title_page, table), "synthetic")
            survey = SimpleNamespace(document=lambda _: document, pages=lambda _: document.pages)
            return list(tenement_references(SimpleNamespace(name=name, listing_code="EXM"), {SHA: EDITION},
                                            survey, {CAPTURE: temporal}, state_names={"Western Australia"}))

        (title, proof), = facts()
        self.assertEqual((title, proof["page"], proof["metadata"]["schedule_date"]), ("E70/5603", 3, "2023-09-15"))
        self.assertEqual(proof["metadata"]["date_anchor"]["page"], 2)
        self.assertFalse(facts(title_page=cover))
        self.assertFalse(facts(title_page=appendix.replace("15 September", "30 September")))
        self.assertFalse(facts(name="Example Project — Northern Resource Scope"))

    def test_only_one_explicit_start_window_within_a_scoped_study(self):
        annual = {"evidence": {"sha256": SHA}, "scope": "Example DFS", "statement_date": "2025-02-01"}
        def facts(text, edition=EDITION):
            survey = SimpleNamespace(pages=lambda _: (text,))
            return list(planned_production_dates([annual], {SHA: edition}, survey, {CAPTURE: TEMPORAL}))
        self.assertFalse(facts("First production shipped in Q4 2028"))
        self.assertFalse(facts("First production expected in Q4 2028\nFirst production expected in 2029"))
        self.assertFalse(facts("First production expected in Q4 2028", {**EDITION, "project_ids": ["one", "two"]}))
        token, scope, day, proof = facts("First production expected in Q4 2028")[0]
        self.assertEqual((token, scope, day, proof["metadata"]["role"]),
                         ("Q4 2028", "Example DFS", "2025-02-01", "ENGINEERING_PLAN"))

    def test_repeated_numeric_disclosure_can_vary_its_caption_but_not_its_value(self):
        item = {"value": "21", "unit": "Mt", "basis": "", "category": "INFERRED_ONLY",
                "scope": "Example Mineral Resource", "evidence": {"metadata": {"cutoff": None, "material": None}}}
        restatement = {**item, "scope": "Example JORC Mineral Resource"}
        self.assertEqual(len(select_readback_items("inf_ore_mt", [item, restatement])), 1)
        self.assertFalse(select_readback_items("inf_ore_mt", [item, {**restatement, "value": "29"}]))

    def test_project_global_statement_takes_precedence_in_display_over_subarea(self):
        subarea = {"value": "21", "unit": "Mt", "basis": "", "category": "INFERRED_ONLY",
                   "scope": "Table 7-2: Example Mineral Resource Estimate – Eastern Dyke",
                   "evidence": {"metadata": {"cutoff": None, "material": None}}}
        full = {**subarea, "value": "29", "scope": "Table 7-1: Example Mineral Resource Estimate – Global"}
        self.assertEqual(select_readback_items("inf_ore_mt", [subarea, full]), (full,))
        self.assertFalse(select_readback_items("inf_ore_mt", [subarea, full, {**full, "value": "30"}]))

    def test_generic_heading_requires_a_named_local_estimate_declaration(self):
        def resolve(declaration, boundary=""):
            doc = PDFDocument(SHA, ("\n".join((
                "Mineral Resource Estimate", boundary, declaration,
                "Classification        Tonnage (Mt)       TREO (ppm)",
                "Inferred              10                 900",
            )),), "synthetic")
            row = discover_page_rows(doc, page=1, include_classified=True)[0]
            project = SimpleNamespace(name="Example Rare Earth Project")
            return native_statement_scope(doc, row, row.cells[0].caption, project)
        scope = resolve("The Example Mineral Resource Estimate is reported at a cut-off grade of 300 ppm TREO")
        self.assertEqual(scope.page, 1)
        self.assertEqual(scope.locator, "PDF page 1, line 3")
        self.assertIsNotNone(resolve("Example Mineral Resource Estimate in accordance with the JORC (2012) Code"))
        self.assertIsNone(resolve("The Other Mineral Resource Estimate is reported for Other Deposit"))
        self.assertIsNone(resolve("Example Mineral Resource Estimate announced previously"))

    def test_numbered_scope_total_requires_exact_member_set(self):
        def resolve(third=""):
            rows = ("Table 3 Example Global Mineral Resource Estimate", "",
                    "Block Id              Nd2O3 (ppm)        Pr6O11 (ppm)",
                    "Block 1               100                10", "Block 2               200                20",
                    third, "Total                 170                17")
            doc = PDFDocument(SHA, ("\n".join(rows),), "synthetic")
            row = discover_page_rows(doc, page=1, include_classified=True)[0]
            project = SimpleNamespace(name="Example — Blocks 1 and 2 resource scope")
            return native_statement_scope(doc, row, row.cells[0].caption, project)
        self.assertIn("Block 1 100 10 Block 2 200 20 Total 170 17", resolve().text)
        self.assertIsNone(resolve("Block 3               300                30"))

    def test_inferred_subtotal_preserves_classification(self):
        label = "Total       Inferred      122,546,251     889"
        self.assertEqual(classified_native_row(label, 6, 9), ("INFERRED_ONLY", "inf"))

    def test_standalone_contained_treo_on_explicit_inferred_total_is_display_only(self):
        text = "\n".join((
            "Table 2: Example Inferred Mineral Resource Estimate",
            "",
            "Block Id       Resource Classification      TREO       HREO     LREO      MREO",
            "                                            (t)        (t)      (t)       (t)",
            "Block 1        Inferred                     260        100      160       68",
            "Block 2        Inferred                     820        330      490       217",
            "Total          Inferred                     1080       430      650       285",
        ))
        doc = PDFDocument(SHA, (text,), "synthetic")
        self.assertFalse(discover_page_rows(doc, page=1))
        (row,) = discover_page_rows(doc, page=1, include_classified=True)
        self.assertEqual([(cell.variable, cell.value.text) for cell in row.cells if cell.variable],
                         [("contained_treo_kt", "1080")])

    def test_coordinate_oxide_readback_requires_exact_scope_row_and_printed_units(self):
        caption = "Table 4 Example Inferred Mineral Resources"
        row = "All Inferred    400.0     145.8     238.5     43.4     170.5"
        doc = PDFDocument(SHA, ("\n".join((
            caption, "Classification   Cut-off TREO1-CeO2   La2O3    CeO2    Pr6O11    Nd2O3",
            "                    ppm                   ppm      ppm      ppm       ppm", row,
        )),), "synthetic")
        box = (1., 1., 2., 2.)
        grade = GeometryCell(1, "170.5", box, "170.5", "nd2o3_ppm", "ppm", "Nd2O3", box, "ppm", box, "Nd2O3")
        cutoff = GeometryCell(1, "400.0", box, "400.0", unit="ppm", header="Cut-off TREO1-CeO2",
                              header_bbox=box, unit_text="ppm", unit_bbox=box)
        original = GeometryRow(1, box, row, (grade, cutoff), "INFERRED_ONLY", "All Inferred", caption, box,
                               "MINERAL_RESOURCE")
        project = SimpleNamespace(name="Example Rare Earth Project")
        survey = SimpleNamespace(document=lambda _: doc, cas=SimpleNamespace(read=lambda _: b"example"),
                                 date_candidates=lambda _: ())
        with (patch("au_ree_v3.census_display_oxide_geometry.oxide_geometry_runtime", return_value="test"),
              patch("au_ree_v3.census_display_oxide_geometry.open_table_geometry") as open_geometry):
            reader = open_geometry.return_value.__enter__.return_value
            reader.page.return_value = (original,)
            (field, value, proof, details), = coordinate_oxide_facts(project, EDITION, survey, TEMPORAL, {"el_nd2o3"})
            self.assertEqual((field, value, details["category"], details["basis"]),
                             ("el_nd2o3", "170.5", "INFERRED_ONLY", "Nd2O3"))
            self.assertEqual(proof["metadata"]["cutoff"]["amount"], "400.0")
            self.assertEqual(proof["metadata"]["cutoff"]["analyte"], "TREO-CeO2")
            other = SimpleNamespace(name="Other Rare Earth Project")
            self.assertFalse(tuple(coordinate_oxide_facts(other, EDITION, survey, TEMPORAL, {"el_nd2o3"})))
            reader.page.return_value = (original, original)
            self.assertFalse(tuple(coordinate_oxide_facts(project, EDITION, survey, TEMPORAL, {"el_nd2o3"})))

    def test_bound_statement_context_replays_scope_and_cutoff_from_the_same_original(self):
        title = "Table 1: Example Inferred Mineral Resource Estimate"
        note = "Mineral resources were reported at a cut-off of 1.75% THM"
        doc = PDFDocument(SHA, ("\n".join((title, note, "Inferred 0.40%")),), "synthetic")
        scope = {"physical_page": 1, "locator": "PDF page 1, line 1", "text": title}
        bound_note = {"physical_page": 1, "locator": "PDF page 1, line 2", "text": note}
        metadata = {
            "temporal_decision_id": TEMPORAL.decision_id,
            "scope_anchor": scope,
            "cutoff_anchor": bound_note,
            "cutoff": {"operator": "", "amount": "1.75", "unit": "%", "analyte": "THM"},
        }
        item = {
            "statement_id": "example-inferred", "statement_date": "", "category": "INFERRED_ONLY",
            "scope": title, "origin": "AS_REPORTED_RESOURCE", "evidence": {
                "sha256": SHA, "page": 1, "locator": "PDF page 1, line 3", "metadata": metadata,
            },
        }
        survey = SimpleNamespace(document=lambda _: doc)

        def facts(entries):
            return {field: (value, proof, fields)
                    for field, value, proof, fields in source_bound_statement_context(entries, survey)}

        records = facts({"el_nd2o3": [item], "el_sm2o3": [item]})
        self.assertEqual(records["mre_scope"][1]["quote"], title)
        self.assertEqual(records["mre_cutoff"][0], "1.75 % THM")
        self.assertEqual(records["mre_cutoff"][1]["quote"], note)
        self.assertEqual(records["mre_cutoff"][1]["metadata"]["measurement_locator"], "PDF page 1, line 3")
        self.assertEqual(records["mre_cutoff"][2]["statement_id"], item["statement_id"])
        self.assertEqual(set(facts({"el_nd2o3": [item], "mre_scope": [item]})), {"mre_cutoff"})

        metadata["cutoff_anchor"] = {**bound_note, "locator": "PDF page 1, line 1"}
        self.assertEqual(set(facts({"el_nd2o3": [item]})), {"mre_scope"})
        metadata["cutoff_anchor"] = bound_note
        metadata["material"] = {"basis": "HEAVY_MINERAL", "denominator": "REPORTED_HEAVY_MINERAL_COMPONENT"}
        self.assertEqual(facts({"el_nd2o3": [item]}), {})
        self.assertEqual({field for field, *_ in source_bound_statement_context(
            {"el_nd2o3": [item]}, survey, heavy_mineral=True)}, {"mre_scope", "mre_cutoff"})
        metadata["material"] = {"basis": "SCREENED_SIZE_FRACTION", "size_fraction": "−45 µm"}
        self.assertEqual(facts({"el_nd2o3": [item]}), {})
        metadata.pop("material")
        metadata["roles"] = {"CUTOFF": {"status": "CONFLICT"}}
        self.assertEqual(set(facts({"el_nd2o3": [item]})), {"mre_scope"})
        metadata["scope_anchor"] = {**scope, "text": "Unrelated scope"}
        self.assertEqual(facts({"el_nd2o3": [item]}), {})

    def test_reviewed_annex_context_preserves_cutoff_basis_and_effective_month(self):
        title = "Table 1 – Example Project Inferred Mineral Resource Estimate (April 2026)"
        note = "Mineral resources reported at a cut-off grade of 325 ppm TREO-CeO2"
        scope = {"physical_page": 4, "locator": "PDF page 4, line 1", "text": title}
        record = {"physical_page": 4, "display_scope": title, "caption_anchors": [scope],
                  "variable": "other_reported_quantity", "value_anchor": {"locator": "PDF page 4, line 6"},
                  "display_context": {"material_basis": "WHOLE_ORE", "reported_cutoff": note,
                                      "reported_cutoff_locator": "PDF page 4, line 9"}}
        temporal = SimpleNamespace(status="ELIGIBLE", cutoff="2026-12-01", publication_date="2026-04-27",
                                   decision_id=TEMPORAL.decision_id)
        project = SimpleNamespace(project_id=EDITION["project_ids"][0])
        entries = {key: [] for key in ("mre_scope", "mre_status", "mre_cutoff", "mre_date")}

        def records(rows, qualified):
            with patch("au_ree_v3.census_display_statement_context.reviewed_resource_layouts", return_value=rows):
                return {field: (value, proof, fields) for field, value, proof, fields in reviewed_statement_context(
                    entries, {}, project, {SHA: EDITION}, None, qualified)}

        rows = [(EDITION, record)]
        found = records(rows * 2, {CAPTURE: temporal})
        self.assertEqual(set(found), set(entries))
        self.assertEqual(found["mre_cutoff"][0], "325 ppm TREO-CeO2")
        self.assertEqual(found["mre_cutoff"][1]["quote"], note)
        self.assertEqual(found["mre_date"][0], "2026-04")
        self.assertEqual(found["mre_date"][1]["metadata"]["date"]["precision"], "MONTH")
        self.assertEqual(found["mre_status"][2]["statement_id"], found["mre_scope"][2]["statement_id"])
        self.assertEqual(records(rows, {}), {})

        entries["mre_scope"].append({"value": "existing scope"})
        other = {**record, "display_context": {**record["display_context"],
                 "reported_cutoff": note.replace("325", "400")}}
        self.assertEqual(set(records(rows + [(EDITION, other)], {CAPTURE: temporal})), {"mre_status", "mre_date"})
        temporal.cutoff = "2026-04-27"
        self.assertNotIn("mre_date", records(rows, {CAPTURE: temporal}))

    def test_reviewed_statement_recognizes_printed_short_dates_and_heavy_mineral_cutoffs(self):
        project = SimpleNamespace(project_id=EDITION["project_ids"][0])
        temporal = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE", cutoff="2026-12-01")
        entries = {field: [] for field in ("mre_scope", "mre_status", "mre_cutoff", "mre_date")}

        def records(title, cutoff):
            scope = {"physical_page": 4, "locator": "PDF page 4, line 1", "text": title}
            record = {"physical_page": 4, "display_scope": title, "caption_anchors": [scope],
                      "value_anchor": {"locator": "PDF page 4, line 6"}, "display_context": {
                          "material_basis": "HEAVY_MINERAL", "reported_cutoff": cutoff,
                          "reported_cutoff_locator": "PDF page 4, line 9"}}
            with patch("au_ree_v3.census_display_statement_context.reviewed_resource_layouts",
                       return_value=[(EDITION, record)]):
                return {field: (value, proof) for field, value, proof, _ in reviewed_statement_context(
                    entries, {}, project, {SHA: EDITION}, None, {CAPTURE: temporal})}

        title = "Table 6: Example Project Mineral Resource for MIN5532 at 31 Dec 2025 (2025 MRE)"
        outputs = records(title, "Mineral Resource reported above a cut-off grade of 1.0% total HM.")
        self.assertEqual(outputs["mre_cutoff"][0], "> 1.0 % total HM")
        self.assertEqual(outputs["mre_date"][0], "2025-12-31")
        self.assertEqual(outputs["mre_date"][1]["metadata"]["date"]["as_reported"], "31 Dec 2025")
        qualifier = "In-situ Mineral Resources were reported by using a 300ppm cut-off based on TREO-CeO2."
        outputs = records("Table 1: Example Inferred Mineral Resource estimates - October 2025", qualifier)
        self.assertEqual(outputs["mre_date"][0], "2025-10")
        self.assertEqual(outputs["mre_cutoff"][0], "300 ppm TREO-CeO2")
        outputs = records(title.replace("at 31", "published at 31"), "cut-off used 1.0%")
        self.assertNotIn("mre_date", outputs)
        self.assertNotIn("mre_cutoff", outputs)

    def test_resource_oxide_panel_keeps_heavy_mineral_denominator_and_native_species(self):
        def rail(label, *items):
            return f"{label:>13}" + "".join(f"{item:>11}" for item in items)

        notice = ("Table 2: REO content in the HM for ABC123 (an allowance for Y2O3 was", "made)")
        section = (
            *notice, "Rare Earth Element Oxide in HM2 (%)",
            rail("Category", "CeO₂", "Nd2O3", "Pr2O3", "Dy2O3", "Y2O3"),
            rail("Measured", "0.71", "0.32", "0.10", "0.052", "0.27"),
            rail("Indicated", "0.79", "0.33", "0.11", "0.044", "0.28"),
            rail("TOTAL3", "0.75", "0.34", "0.12", "0.046", "0.29"),
            "Mineral Resources are reported at a cut-off grade of 1.0% HM.",
            "The rare earth element oxide is reported as a percentage of the HM content from the reported Mineral",
            "Resource.",
        )

        def facts(text, name="Example Mineral Sands Project — ABC Corp ABC123"):
            document = PDFDocument(SHA, (text,), "synthetic")
            needed = {"el_ceo2", "el_nd2o3", "el_pr6o11", "el_dy2o3", "el_y2o3"}
            return {field: (value, proof, extra) for field, value, proof, extra in heavy_mineral_oxide_facts(
                SimpleNamespace(name=name), EDITION, TEMPORAL, document, needed)}

        text = "\n".join(section)
        values = facts(text)
        self.assertEqual(set(values), {"el_ceo2", "el_nd2o3", "el_dy2o3", "el_y2o3"})
        value, proof, fields = values["el_dy2o3"]
        self.assertEqual((value, fields["material"], fields["basis"], fields["unit"], fields["category"]),
                         ("0.046", "HEAVY_MINERAL", "Dy2O3", "%", "TOTAL"))
        self.assertEqual(proof["metadata"]["cutoff"]["analyte"], "HM")
        self.assertIn("allowance for Y2O3 was made", fields["scope"])
        self.assertFalse(facts(text, name="Example Mineral Sands Project — ABC Corp ABC124"))
        self.assertFalse(facts(text.replace("content from the reported Mineral", "from drillhole sample")))
        self.assertFalse(facts(text.replace("0.046", "n/a")))

    def test_reviewed_classified_quantity_requires_the_printed_resource_category_and_whole_ore(self):
        title = "Table 3: Example Project Mineral Resource estimate (Inferred)"
        source = {"physical_page": 4, "locator": "PDF page 4, line 1", "text": title}
        row = {"physical_page": 4, "locator": "PDF page 4, line 6", "text": "Total 192,000,000 0.09"}
        record = {"physical_page": 4, "display_scope": title, "caption_anchors": [source], "row_anchor": row,
                  "variable": "ore_mt", "chemical_basis": None, "native_unit": "t",
                  "value_anchor": {**row, "text": "192,000,000", "locator": "PDF page 4, line 6, columns 10-20"},
                  "header_anchor": {**source, "text": "Tonnes"}, "unit_anchor": {**source, "text": "(t)"},
                  "display_context": {"material_basis": "WHOLE_ORE"}}
        project = SimpleNamespace(project_id=EDITION["project_ids"][0])
        time = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE", cutoff="2026-12-01")

        def quantities(*records):
            with patch("au_ree_v3.census_display_statement_context.reviewed_resource_layouts",
                       return_value=[(EDITION, item) for item in records]):
                return [(key, value, proof, fields) for key, value, proof, fields in reviewed_statement_context(
                    {}, {}, project, {SHA: EDITION}, None, {CAPTURE: time}) if key.startswith(("mi_", "inf_"))]

        (key, value, proof, fields), = quantities(record)
        self.assertEqual((key, value, fields["unit"], fields["raw_value"]),
                         ("inf_ore_mt", "192.000000", "Mt", "192,000,000"))
        self.assertEqual(proof["metadata"]["unit_conversion"]["power_of_ten"], -6)
        self.assertFalse(quantities({**record, "display_scope": title.replace("(Inferred)", "(Indicated and Inferred)")}))
        self.assertFalse(quantities({**record, "display_context": {"material_basis": "CONCENTRATE"}}))
        self.assertFalse(quantities({**record, "variable": "other_reported_quantity"}))
        self.assertFalse(quantities(record, {**record, "value_anchor": {**record["value_anchor"], "text": "192,000,100"}}))

    def test_archive_bound_requires_corroborated_date_and_exact_pdf(self):
        pid = EDITION["project_ids"][0]
        project = SimpleNamespace(project_id=pid, listing_code="EXM", name="Example Rare Earths Project")
        url = EDITION["final_url"]
        edition = {**EDITION, "url": url}
        plan = {"schema": "census-issuer-archive-bounds-v1", "link_plan_sha256": "1" * 64,
                "records": [{"project_id": pid, "ticker": "EXM", "scope_reference": "Example",
                             "source_sha256": SHA, "url": url, "exchange_document_id": "02825161",
                             "issuer_index_intake_sha256": "2" * 64, "exchange_index_intake_sha256": "3" * 64,
                             "pdf_intake_sha256": "4" * 64}]}
        title = "Table 1: Example Project Inferred Mineral Resource Estimate"
        document = PDFDocument(SHA, ("ASX: EXM\n4 July 2024\n\nExample Metals is pleased to announce a maiden "
                                     "Mineral Resource Estimate for the Example Project.", title), "synthetic")
        record = {"display_scope": title, "caption_anchors": [
                  {"physical_page": 2, "locator": "PDF page 2, line 1", "text": title}]}
        survey = SimpleNamespace(document=lambda _: document, cas=SimpleNamespace(
            read=lambda key: b"archive contents" if key == "e" * 64 else
            b'{"schema":"public-source-intake-receipt-v1","entries":[]}'))
        announcement = "Maiden Mineral Resource Estimate for the Example Project"
        page = {"project_id": pid, "page_url": "https://issuer.example/archives/", "html_sha256": "f" * 64,
                "leads": [{"url": url, "anchor_text": f"04/07/2024 {announcement}"}]}
        row = {"document_id": "02825161", "archive_day": "2024-07-04", "headline": announcement}
        inputs = {"census_issuer_archive_bounds_v1": plan, "issuer_link_discovery_v1": {"entries": []}}

        def bound(source_sha=SHA, cutoff="2026-12-01"):
            with (
                patch("au_ree_v3.census_estimate_dates.replay_pdf_link_pages", return_value=[page]),
                patch("au_ree_v3.census_estimate_dates.parse_archive_index", return_value=[row]),
                patch("au_ree_v3.census_estimate_dates.exact_public_response", side_effect=[
                    {"sha256": "e" * 64}, {"sha256": source_sha, "at": "2026-12-03T08:00:00+00:00"},
                ]),
            ):
                return reviewed_archive_date(inputs, project, edition, record, survey, cutoff)

        label, proof, fields = bound()
        self.assertEqual((label, fields["date_basis"]), ("≤ 2024-07-04", "PUBLICATION_UPPER_BOUND"))
        self.assertIsNone(proof["metadata"]["temporal_decision"]["effective_date"])
        self.assertIsNone(bound(source_sha="d" * 64))
        self.assertIsNone(bound(cutoff="2024-07-03"))
        row["archive_day"] = "2024-07-05"
        self.assertIsNone(bound())

    def test_reaffirmed_panel_rejects_shifted_original_number_lanes(self):
        text = (("CeO2", "Tonnes", "La2O3", "CeO2"),
                ("(ppm)", "(Mt)", "(ppm)", "(ppm)"),
                ("325", "150", "93", "530"))
        lines = tuple(tuple(PositionedText(token, (i * 20, n * 10, i * 20 + 10, n * 10 + 5))
                            for i, token in enumerate(row)) for n, row in enumerate(text))
        reader = SimpleNamespace(word_lines=lambda _: lines)
        self.assertEqual(_physical_panel_geometry(reader, 1, *lines), lines)
        shifted = (*lines[2][:2], PositionedText("93", (65, 20, 72, 25)), lines[2][3])
        reader.word_lines = lambda _: (*lines[:2], shifted)
        self.assertIsNone(_physical_panel_geometry(reader, 1, *lines))

    def test_reported_magnet_grade_requires_the_matching_cutoff_column_and_footnote(self):
        caption = "Table 2: Example Project Inferred MRE"
        native = (
            ((0, "Cut-off"),),
            ((0, "TREO-"), (1, "Tonnes"), (2, "TREO"), (3, "MREO2")),
            ((0, "CeO2"), (1, "(Mt)"), (2, "(ppm)"), (3, "(ppm)")),
            ((0, "(ppm)"),),
            ((0, "325"), (1, "15"), (2, "1,000"), (3, "180")),
            ((0, "475"), (1, "9"), (2, "1,200"), (3, "220")),
        )
        heading = tuple(PositionedText(word, (n * 20, 0, n * 20 + 10, 5)) for n, word in enumerate(caption.split()))
        lines = (heading, *(tuple(PositionedText(token, (i * 20, n * 10, i * 20 + 10, n * 10 + 5))
                                  for i, token in row) for n, row in enumerate(native, 1)))
        body = "\n".join((caption, *("   ".join(v for _, v in row) for row in native),
                          "(Rounding errors are apparent)", "2", "MREO = Pr6O11 + Nd2O3 + Tb4O7 + Dy2O3"))
        base = {"analyte": "TREO-CeO2", "unit": "ppm", "amount": "325"}
        tonnes = {"value": "15", "unit": "Mt"}
        grade = {"value": "1000", "unit": "ppm"}
        project = SimpleNamespace(name="Example Rare Earths Project", aliases=())

        def records(text=body, physical=lines, cutoff=base, entity=project):
            pdf = PDFDocument(SHA, (text,), "synthetic")
            reader = SimpleNamespace(word_lines=lambda _: physical)
            return list(_direct_magnet_records(reader, pdf, entity, cutoff, tonnes, grade))

        (_, row, cell, header, unit, members, rounding), = records()
        self.assertEqual((row.text, cell.text, header.text, unit.text), ("325 15 1,000 180", "180", "MREO2", "(ppm)"))
        self.assertEqual([part["text"] for part in members], ["2", "MREO = Pr6O11 + Nd2O3 + Tb4O7 + Dy2O3"])
        self.assertEqual(rounding["text"], "(Rounding errors are apparent)")
        self.assertFalse(records(cutoff={**base, "amount": "475"}))
        self.assertFalse(records(text=body.replace("Tb4O7", "Gd2O3")))
        self.assertFalse(records(entity=SimpleNamespace(name="Other Project", aliases=())))
        displaced = (*lines[5][:3], PositionedText("180", (80, 50, 90, 55)))
        self.assertFalse(records(physical=(*lines[:5], displaced, *lines[6:])))

    def test_screened_oxide_columns_preserve_the_evidenced_particle_fraction(self):
        caption = "Table 1. Example Inferred Mineral Resource Estimate of Rare Earth Oxides using a cut-off of 400ppm TREO"
        subtitle = "Rare Earth Oxide Resource"
        note = "The REE content reported in this resource only reflects the -45µm size fraction."
        native = "\n".join((caption, subtitle, "TREO      La2O3      CeO2", "(ppm)     (ppm)      (ppm)", "1000      250.1      350.2"))

        def physical(tokens, top):
            return tuple(PositionedText(word, (i * 20, top, i * 20 + 10, top + 5)) for i, word in enumerate(tokens.split()))

        original = (physical(caption, 0), physical(subtitle, 10), physical("(ppm) (ppm) (ppm)", 30), physical("1000 250.1 350.2", 40))
        labels = physical("TREO La2O3 CeO2", 20)
        project = SimpleNamespace(name="Example Project")
        when = SimpleNamespace(status="ELIGIBLE", publication_date=None, decision_id="f" * 64,
                               earliest_proven_public_date="2025-02-01")
        survey = SimpleNamespace(cas=SimpleNamespace(read=lambda _: b"mock"))

        def extract(basis=note, headings=labels, temporal=when, rows=original):
            reader = SimpleNamespace(word_lines=lambda _: rows, vertical_labels=lambda _: headings)
            document = PDFDocument(SHA, (native, basis), "synthetic")
            with patch("au_ree_v3.census_display_oxide_geometry.open_table_geometry") as open_geometry:
                open_geometry.return_value.__enter__.return_value = reader
                return list(_screened_fraction_oxides(project, EDITION, survey, temporal, document, {"el_la2o3", "el_ceo2"}))

        values = extract()
        self.assertEqual({key: value for key, value, _, _ in values}, {"el_la2o3": "250.1", "el_ceo2": "350.2"})
        for _, _, proof, fields in values:
            self.assertEqual(fields["material"], "SCREENED_SIZE_FRACTION · −45 µm")
            self.assertEqual(proof["metadata"]["denominator_anchor"]["physical_page"], 2)
            self.assertEqual(proof["metadata"]["cutoff"]["amount"], "400")
            self.assertEqual(proof["metadata"]["first_proven_public_by"], "2025-02-01")
        self.assertEqual(extract(basis="The sample was screened to -45 µm."), [])
        self.assertEqual(extract(temporal=SimpleNamespace(status="CANDIDATE")), [])
        self.assertEqual(extract(rows=(*original, physical("1100 300.2 500.1", 50))), [])
        misplaced = (*labels[:2], PositionedText("CeO2", labels[1].bbox))
        self.assertEqual(extract(headings=misplaced), [])

    def test_footer_caption_bindings_keep_total_and_deposit_rows_distinct(self):
        caption = "Table 1: Example Project, First and Second Deposits - Indicated and Inferred TREO Mineral Resource"
        native = (
            ((0, "Cut-off"),),
            ((3, "Tonnes"), (4, "TREO*"), (5, "Pr6O11"), (6, "Nd2O3")),
            ((0, "(TREO"), (1, "Deposit"), (2, "Category")),
            ((3, "(Mt)"), (4, "(ppm)"), (5, "ppm"), (6, "ppm")),
            ((0, "ppm)"),),
            ((0, "600"),),
            ((1, "Second"), (2, "Inferred"), (3, "10"), (4, "1000"), (5, "47"), (6, "120")),
            ((2, "Indicated"), (2.5, "+")),
            ((1, "TOTAL"), (3, "20"), (4, "1100"), (5, "55"), (6, "193")),
            ((2, "Inferred"),), ((0, "*"), (1, "TREO"), (2, "="), (3, "Pr6O11"),),
            tuple(enumerate(caption.split())),
        )
        positions = tuple(tuple(PositionedText(token, (i * 20, n * 10, i * 20 + 8, n * 10 + 5))
                                for i, token in row) for n, row in enumerate(native))
        body = "\n".join("   ".join(v for _, v in row) for row in native)
        project = SimpleNamespace(name="Example Project")
        when = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE")
        survey = SimpleNamespace(cas=SimpleNamespace(read=lambda _: b"mock"))

        def extract(rows=positions):
            pdf = PDFDocument(SHA, (body,), "synthetic")
            reader = SimpleNamespace(word_lines=lambda _: rows)
            with patch("au_ree_v3.census_display_oxide_geometry.open_table_geometry") as geometry:
                geometry.return_value.__enter__.return_value = reader
                return list(_trailing_caption_oxides(project, EDITION, survey, when, pdf, {"el_nd2o3"}))

        (column, value, proof, details), = extract()
        self.assertEqual((column, value, details["category"]), ("el_nd2o3", "193", "TOTAL"))
        self.assertEqual(proof["metadata"]["cutoff"]["amount"], "600")
        self.assertEqual(proof["quote"], "TOTAL 20 1100 55 193")
        item = {**details, "value": value, "evidence": proof}
        self.assertEqual(select_readback_items(column, [item]), (item,))
        self.assertFalse(extract((*positions[:9], (PositionedText("Inferred", (20, 90, 28, 95)),), *positions[10:])))
        self.assertFalse(extract((*positions[:5], positions[5], positions[5], *positions[6:])))

    def test_centered_project_oxide_panel_retains_raw_unknown_component_denominator(self):
        def rail(label, category, *items):
            return f"{label:>10}  {category:>12}" + "".join(f"{item:>14}" for item in items)

        native = "\n".join((
            "Table 3: Example Project Mineral Resource estimate (Inferred)",
            "Rare Earth Oxides",
            rail("Project", "Category", "La2O3", "CeO2", "Sm 2O3", "Nd2O3", "TREO + Y2O3"),
            rail("", "", "(%)", "(%)", "(%)", "(%)", "(%)"),
            rail("", "Inferred", "0.100", "0.200", "0.300", "0.400", "1.000"),
            rail("Example", ""),
            rail("", "Total(1)", "0.100", "0.200", "0.300", "0.400", "1.000"),
            "Notes: Rounding applies.",
            "1  Mineral resources reported at a cut-off grade of 1.75% THM",
            "3  In-Situ TREO Grade is calculated by THM Grade (3.05%) multiplied by TREO Grade (3.00%)",
        ))

        def facts(text=native):
            doc = PDFDocument(SHA, (text,), "synthetic")
            survey = SimpleNamespace(document=lambda _: doc)
            project = SimpleNamespace(name="Example Critical Mineral Project — Issuer")
            with patch("au_ree_v3.census_display_oxide_geometry.oxide_geometry_runtime", return_value=None):
                return list(coordinate_oxide_facts(project, EDITION, survey, TEMPORAL,
                             {"el_la2o3", "el_ceo2", "el_sm2o3", "el_nd2o3", "el_y2o3"}))

        values = {field: (value, proof, context) for field, value, proof, context in facts()}
        self.assertEqual(set(values), {"el_la2o3", "el_ceo2", "el_sm2o3", "el_nd2o3"})
        sm, proof, ctx = values["el_sm2o3"]
        self.assertEqual(sm, "0.300")
        self.assertEqual(ctx["basis"], "Sm2O3")
        self.assertEqual(proof["metadata"]["header"]["text"], "Sm 2O3")
        self.assertEqual(proof["metadata"]["cutoff"]["amount"], "1.75")
        self.assertIsNone(proof["metadata"]["material"])
        self.assertFalse(facts(native.replace(rail("Example", ""), rail("Other", ""))))
        self.assertFalse(facts(native.replace(rail("", "Total(1)", "0.100", "0.200", "0.300", "0.400", "1.000"),
                                              rail("", "Total(1)", "0.100", "0.200", "0.900", "0.400", "1.000"))))
        self.assertFalse(facts(native.replace("multiplied by TREO", "multiplied by zircon")))

    def test_inferred_oxide_panel_preserves_reported_thm_and_excludes_wrapped_total(self):
        def rail(label, category, *items):
            return f"{label:>10}  {category:>12}" + "".join(f"{item:>12}" for item in items)

        lines = (
            "Table 1: Example Mineral Resource Estimate (Inferred)",
            "Rare Earth Oxides",
            rail("", "", "", "", "", "", "TREO"),
            rail("Area", "Resource", "La2O3", "CeO2", "Pr6O11", "Nd2O3", "+Y2O3"),
            rail("", "", "(%)", "(%)", "(%)", "(%)", "(%)"),
            rail("Example", "Inferred", "0.10%", "0.20%", "0.30%", "0.40%", "1.00%"),
            rail("", "Total 1", "0.10%", "0.20%", "0.30%", "0.40%", "1.00%"),
            "Table 2: Example strandline subsection",
            "1. Mineral resource reporting THM reported at a cut-off of 1% TVHM (THM x TVHM)",
            "3. The Example Mineral Resource has oxide percentages based on THM percentages.",
        )
        needed = {"el_la2o3", "el_ceo2", "el_pr6o11", "el_nd2o3", "el_y2o3"}
        native = "\n".join(lines)

        def facts(text=native, name="Example Mineral Sands Project — Issuer"):
            pdf = PDFDocument(SHA, (text,), "synthetic")
            survey = SimpleNamespace(document=lambda _: pdf)
            with patch("au_ree_v3.census_display_oxide_geometry.oxide_geometry_runtime", return_value=None):
                return list(coordinate_oxide_facts(SimpleNamespace(name=name), EDITION, survey, TEMPORAL, needed))

        result = facts()
        self.assertEqual([(field, token) for field, token, *_ in result],
                         [("el_la2o3", "0.10"), ("el_ceo2", "0.20"), ("el_pr6o11", "0.30"), ("el_nd2o3", "0.40")])
        self.assertEqual(result[0][2]["metadata"]["denominator_anchor"]["line"], 10)
        self.assertEqual(result[0][2]["metadata"]["cutoff"]["analyte"], "TVHM")
        self.assertEqual(result[0][2]["metadata"]["value_anchor"]["text"], "0.10%")
        self.assertEqual(result[0][3]["material"], "HEAVY_MINERAL · THM")
        self.assertEqual(result[0][3]["category"], "INFERRED_ONLY")
        self.assertFalse(facts(native.replace("oxide percentages based on THM", "product percentages based on THM")))
        self.assertFalse(facts(native.replace("+Y2O3", "      ")))
        self.assertFalse(facts(native, "Example — Other area resource scope"))

    def test_grouped_oxide_panel_requires_linked_material_note_and_registered_area(self):
        def line(subject, category, *values):
            return f"{subject:12}{category:18}" + "".join(f"{value:<12}" for value in values).rstrip()

        def read(parent="Example", note="2    Oxides are reported as a percentage of in situ THM content",
                 subtotal="Total(1)", last_value="0.43"):
            table = "\n".join((
                "Table 8: Area 1Mineral Resource Statement as of 15 October 2025",
                "Rare Earth Oxides (2)",
                line("Area", "Resource", "La2O3", "CeO2", "Pr6O11", "Nd2O3"),
                line("", "Category"),
                line("", "", "(%)", "(%)", "(%)", "(%)"),
                line("", "Measured", "0.45", "0.95", "0.11", "0.40"),
                line("Area 1", "Indicated", "0.50", "1.03", "0.12", "0.44"),
                line("", subtotal, "0.48", "1.00", "0.12", last_value),
                "Notes:", "1    Mineral resources reported at a cut-off grade of 1% THM", note,
            ))
            relation = "Table 3: Area 1 Mineral Resource Estimate as at 15 October 2025\n"
            doc = PDFDocument(SHA, (relation + line("Area 1", parent, "Indicated", "69"), table), "synthetic")
            project = SimpleNamespace(name="Example — Area 1 resource scope")
            survey = SimpleNamespace(document=lambda _: doc, date_candidates=lambda _: ())
            with patch("au_ree_v3.census_display_oxide_geometry.oxide_geometry_runtime", return_value=None):
                return tuple(coordinate_oxide_facts(project, EDITION, survey, TEMPORAL, {"el_nd2o3"}))

        (field, value, proof, details), = read()
        self.assertEqual((field, value, details["category"], details["unit"]), ("el_nd2o3", "0.43", "TOTAL", "%"))
        self.assertEqual(details["statement_date"], "2025-10-15")
        self.assertEqual(proof["metadata"]["material"]["denominator"], "IN_SITU_THM")
        self.assertEqual(proof["metadata"]["cutoff"]["analyte"], "THM")
        self.assertFalse(read(parent="Other Project"))
        self.assertFalse(read(note="3    Oxides are reported as a percentage of in situ THM content"))
        self.assertFalse(read(note="2    Oxides are reported as a percentage of concentrate"))
        self.assertFalse(read(subtotal="Inferred"))
        self.assertFalse(read(last_value="          0.43"))

    def test_registered_estimate_date_uses_the_local_header_before_the_original_row(self):
        text = "\n".join((
            "MINERAL RESOURCE STATEMENT – EXAMPLE", "As at 22 September 2026 1", "Total   100   150", "",
            "As at 30 June 2025 2", "Total   90    130",
        ))
        document = PDFDocument(SHA, (text,), "synthetic")
        name = SimpleNamespace(name="Example Rare Earths Project — As at 22 September 2026 resource scope")
        qualified = {CAPTURE: SimpleNamespace(status="ELIGIBLE", cutoff="2026-12-01", publication_date="2026-10-01", decision_id="a" * 64)}
        def get(line, quote, *, eligible=qualified):
            detail = {"evidence": {"sha256": SHA, "page": 1, "quote": quote, "locator": f"PDF page 1, line {line}"}}
            project = {"entries": {"mre_date": [], "mre_status": []}, "mre_details": [detail]}
            return list(display_estimate_dates(project, name, {SHA: EDITION},
                                               SimpleNamespace(document=lambda _: document), eligible))
        (day, proof, fields), = get(3, "Total 100 150")
        self.assertEqual(day, "2026-09-22")
        self.assertEqual(proof["locator"], "PDF page 1, line 2")
        self.assertEqual(fields["date_basis"], "ESTIMATE_EFFECTIVE_DATE")
        self.assertFalse(get(6, "Total 90 130"))
        self.assertFalse(get(6, "Total 100 150"))
        self.assertFalse(get(3, "Total 100 150", eligible={}))
        premature = {CAPTURE: SimpleNamespace(status="ELIGIBLE", cutoff="2026-09-01")}
        self.assertFalse(get(3, "Total 100 150", eligible=premature))

    def test_existing_qualified_mre_release_is_only_an_upper_bound(self):
        proof = {"published_at": "2023-06-01"}
        mle = {"origin": "PUBLISHED_MILESTONE", "date_basis": "PUBLICATION_UPPER_BOUND",
               "scope": "Example Project", "statement_date": "2023-06-01", "evidence": proof}
        project = {"entries": {"mre_date": [], "mre_status": [mle]}, "mre_details": []}
        (day, same_proof, fields), = display_estimate_dates(project, SimpleNamespace(), {}, None, {})
        self.assertEqual(day, "2023-06-01")
        self.assertEqual(same_proof, proof)
        self.assertEqual(fields["context"]["effective_date_upper_bound"], day)
        self.assertEqual(fields["date_basis"], "PUBLICATION_UPPER_BOUND")
        project["entries"]["mre_date"].append({"value": "2023-05-01"})
        self.assertFalse(list(display_estimate_dates(project, SimpleNamespace(), {}, None, {})))

    def test_heavy_mineral_resource_context_does_not_supply_treo_grades(self):
        text = "\n".join((
            "Table 1: West Example Mineral Resource Estimate",
            "Category     Material Tonnes       HM (%)",
            "Measured     9.0                   40",
            "Inferred     5.0                   12",
            "Total        14.0                  30",
            "Notes: Mineral Resources are reported at a cut-off grade of 3.0% HM",
        ))
        def facts(native, name="Example Mineral Sands Project"):
            doc = PDFDocument(SHA, (native,), "synthetic")
            return list(heavy_mineral_context(SimpleNamespace(name=name), EDITION, TEMPORAL, doc))

        recovered = {key: (value, proof, fields) for key, value, proof, fields in facts(text)}
        self.assertEqual(set(recovered), {"mre_status", "mre_scope", "mre_cutoff"})
        self.assertEqual(recovered["mre_scope"][0], "West Example")
        self.assertEqual(recovered["mre_cutoff"][0], "3.0 % HM")
        self.assertIn("cut-off grade of 3.0% HM", recovered["mre_cutoff"][1]["quote"])
        self.assertEqual(recovered["mre_cutoff"][2]["basis"], "HM")
        self.assertFalse(facts(text.replace("Mineral Resource Estimate", "Ore Reserve Estimate")))
        self.assertFalse(facts(text.replace("HM (%)", "HM (%) and TREO (ppm)")))
        self.assertFalse(facts(text.replace("West Example", "West Other")))
        self.assertFalse(facts(text, "Example — East resource scope"))
        self.assertFalse(facts(text + "\nNotes: Mineral Resources are reported at a cut-off grade of 2.0% HM"))

    def test_transposed_oxide_table_replays_only_the_named_dated_total(self):
        summary = "Table 1: Parent Project/Named Deposit Mineral Resource estimate as at 12 December 2016"
        detailed = "\n".join(" " * 32 + line if line.startswith("    ") else line for line in (
            "Table 2: Named Deposit Mineral Resource estimate as at 12 December 2016, all attributes",
            "    Attribute      Measured    Indicated     Inferred        Total or average",
            "    Y2O3 (%)          0.02                     0.03                 0.03",
            "For personal use only",
            "    Nd2O3 (%)         0.11                     0.12                 0.12",
            "    Dy2O3 (%)         0.31                     0.41",
            "    Er2O (%)          0.01                     0.01                 0.01",
            "    Notes: No cut-off grade has been applied to the estimate.",
        ))
        project = SimpleNamespace(name="Parent Project")
        survey = SimpleNamespace(date_candidates=lambda _: ())

        def facts(first, second=detailed):
            document = PDFDocument(SHA, (first, second), "synthetic")
            needed = {"el_y2o3", "el_nd2o3", "el_dy2o3", "el_er2o3"}
            return list(transposed_oxide_facts(project, EDITION, survey, TEMPORAL, document, needed))

        recovered = facts(summary)
        self.assertEqual([(field, value) for field, value, *_ in recovered], [("el_y2o3", "0.03"), ("el_nd2o3", "0.12")])
        first = recovered[0][2]["metadata"]
        self.assertEqual(first["category_header"]["text"], "Total or average")
        self.assertEqual(first["reported_no_cutoff_anchor"]["physical_page"], 2)
        self.assertEqual(recovered[0][3]["statement_date"], "2016-12-12")
        self.assertIsNone(first["material"])
        self.assertFalse(facts(summary.replace("2016", "2017")))
        self.assertFalse(facts(summary.replace("Named Deposit", "Other Deposit")))
        self.assertFalse(facts(summary, detailed.replace("Total or average", "Inferred")))

    def test_wrapped_inferred_area_uses_its_row_and_explicit_caption_cutoff(self):
        lines = (
            "Table 1: Inferred Mineral Resources at Example above 0.2% TREO",
            "                   Tonnes        TREO        TREO",
            "        Area",
            "                    (Mt)         (%)         (t)",
            "       Example",
            "                    0.69         0.33        2,266",
            "        12&13",
            "       Example 11   0.30         0.32        670",
            "        Total       0.99         0.32        3,221",
        )
        document = PDFDocument(SHA, ("\n".join(lines),), "synthetic")
        row, total = discover_page_rows(document, page=1, include_classified=True)
        scope = SimpleNamespace(name="Example — 12&13 resource scope")
        self.assertIn("12&13", stacked_inferred_area(document, row, row.cells[0].caption, scope).text)
        self.assertIsNone(stacked_inferred_area(document, total, total.cells[0].caption, scope))
        self.assertIsNone(stacked_inferred_area(document, row, row.cells[0].caption,
                                              SimpleNamespace(name="Example — 11&13 resource scope")))
        self.assertEqual(resource_area_caption_cutoff(lines[0])["amount"], "0.2")
        self.assertIsNone(resource_area_caption_cutoff(lines[0] + " excluding CeO2"))

    def test_named_resource_aggregate_panel_keeps_subareas_out_of_the_whole_scope(self):
        text = "\n".join(("Table 3 Wolverine Mineral Resource estimate", "Wolverine Open Pit",
                          "Inferred     0.1     300", "Wolverine Underground", "Inferred     2.3     640",
                          "Wolverine Total", "Inferred     2.4     630", "Notes: reported in Mt and ppm"))
        document = PDFDocument(SHA, (text,), "synthetic")
        project = SimpleNamespace(name="Browns Range Project — Wolverine scope")
        caption = (SimpleNamespace(physical_page=1, line=1),)
        for line in (3, 5, 7):
            self.assertEqual(resource_subpanel(document, SimpleNamespace(physical_page=1, row_line=line),
                                               project, caption), (6, "Wolverine Total"))

    @unittest.skipUnless(os.environ.get("AU_REE_PUBLIC_DISCLOSURE_FIXTURE"), "Exact public disclosure annex unavailable")
    def test_actual_public_annex_restores_scoped_forecast_and_rejects_changed_locator(self):
        fixture = Path(os.environ["AU_REE_PUBLIC_DISCLOSURE_FIXTURE"])
        raw = json.loads((fixture / "public-disclosures.json").read_bytes())
        profile = load_profile(CONFIG / "au_ree_census_evidence_fill_v16.json")
        projects = {p.project_id: p for p in load_registry(profile.registry_path).projects}
        pid = "AU-216d0983f6892f9b58f9"
        pin = next(row for row in raw["records"] if row["source_sha256"].startswith("452dabd702e88"))
        bundle = {"schema": SCHEMA, "records": [pin]}
        survey = CensusSourceSurvey([], fixture / "cas-a")
        evidence, _, dates = supplemental_display_editions(bundle, survey, projects, profile.timezone, "2026-12-01")
        self.assertEqual(dates, {(pid, pin["source_sha256"]): "2026-08-18"})
        cases = json.loads((CONFIG / "production_forecast_bindings_v12.json").read_bytes())["cases"]
        forecasts = list(supplemental_forecasts(cases, evidence, projects, survey, "2026-12-01"))
        self.assertIn("29,000", [row[1][-1].get("raw_value") for row in forecasts])
        changed = {"url": pin["url"], "final_url": pin["url"], "sha256": SHA, "kind": "pdf"}
        for original, last_day in (([changed], "2026-12-01"), ([], "2026-08-17")):
            with self.subTest(original=original, cutoff=last_day):
                blocked = CensusSourceSurvey(original, fixture / "cas-a")
                again, _, dates = supplemental_display_editions(bundle, blocked, projects, profile.timezone, last_day)
                self.assertFalse(again)
                self.assertFalse(dates)

    @unittest.skipUnless(os.environ.get("AU_REE_PUBLIC_DISCLOSURE_FIXTURE"), "Exact public disclosure annex unavailable")
    def test_koppamurra_graded_row_and_continued_oxide_table(self):
        fixture = Path(os.environ["AU_REE_PUBLIC_DISCLOSURE_FIXTURE"])
        pins = json.loads((fixture / "public-disclosures.json").read_bytes())["records"]
        digest = next(r["source_sha256"] for r in pins if "070zynmdxyzqzd.pdf" in r["url"])
        survey = CensusSourceSurvey([{"sha256": digest, "kind": "pdf"}], fixture / "cas-a")
        document = survey.document(digest)
        rows = {row.row_line: row for row in survey.native_rows(digest, include_classified=True) if row.physical_page == 28}
        inferred = rows[39]
        self.assertEqual(inferred_mass_companion(document, inferred, inferred.cells[0].caption)[2], "130")
        total = rows[40]
        found = {role[0]: value.text for role, value, *_ in continued_oxide_cells(
            document, total, total.cells[0].caption[0].text,
        )}
        self.assertEqual(len(found), 9)
        self.assertEqual(found["dy2o3_ppm"], "19")
        self.assertEqual(found["y2o3_ppm"], "104")

    @unittest.skipUnless(os.environ.get("AU_REE_PUBLIC_DISCLOSURE_FIXTURE"), "Exact public disclosure annex unavailable")
    def test_scope_below_narraburra_aggregate_only_with_original_headers(self):
        fixture = Path(os.environ["AU_REE_PUBLIC_DISCLOSURE_FIXTURE"])
        digest = "716da939dba80b7c057a71e1190a3fa96f6d8b0342029910b3fce8b597925707"
        survey = CensusSourceSurvey([{"kind": "pdf", "sha256": digest}], fixture / "cas-a")
        document = survey.document(digest)
        row = next(r for r in survey.native_rows(digest, include_classified=True) if (r.physical_page, r.row_line) == (94, 26))
        headers = tuple(c.header for c in row.cells if c.variable and c.header)
        context = {"physical_page": 94, "row_line": 26, "row_text": document.locate(94, line=26).text}
        with self.assertRaises(DocumentError):
            bind_statement_qualifiers(document, row.cells[0].caption, **context)
        proof = bind_statement_qualifiers(document, row.cells[0].caption, trailing_headers=headers, **context)
        self.assertEqual(proof["row_locator"], "PDF page 94, line 26")
        self.assertEqual([c.value.text for c in row.cells if c.variable in {"ore_mt", "grade"}], ["47.4", "697.89"])

    @unittest.skipUnless(os.environ.get("AU_REE_R109_CAS"), "Exact government recapture CAS unavailable")
    def test_partial_government_recapture_keeps_the_batch_running(self):
        inputs, _ = open_inputs(CONFIG, ROOT / "docs/research")
        pin = inputs["census_government_title_readback_v1"]
        source = CensusSourceSurvey([], Path(os.environ["AU_REE_R109_CAS"]))
        with TemporaryDirectory() as path:
            partial = CensusSourceSurvey([], Path(path))
            partial.cas.put(source.cas.read(pin["intake_sha256"]))
            self.assertEqual(list(government_title_readback(inputs, {}, {}, partial, "2026-12-01")), [])

    @unittest.skipUnless(os.environ.get("AU_REE_R109_CAS"), "Separate exact ASX source CAS unavailable")
    def test_actual_asx_edition_preserves_two_independent_scenarios(self):
        profile = load_profile(CONFIG / "au_ree_census_evidence_fill_v16.json")
        pin, = json.loads((CONFIG / "census_alternative_study_editions_v1.json").read_bytes())["records"]
        project = next(p for p in load_registry(profile.registry_path).projects if p.project_id == pin["project_id"])
        survey = CensusSourceSurvey([], Path(os.environ["AU_REE_R109_CAS"]))
        cases = json.loads((CONFIG / "production_forecast_bindings_v12.json").read_bytes())["cases"]
        facts = list(alternative_study_facts(pin, cases, project, survey, profile.timezone, "2026-12-01"))
        rates = {(role, fields["raw_value"], proof["page"]) for field, _, role, proof, fields in facts
                 if field == "forecast_annual_output"}
        self.assertEqual(rates, {("FORECAST", "8,300", 8), ("ENGINEERING_PLAN", "9,300", 8)})
        self.assertEqual({proof["sha256"] for _, _, _, proof, _ in facts}, {pin["source_sha256"]})
        self.assertFalse(list(alternative_study_facts(pin, cases, project, survey, profile.timezone, "2026-10-19")))
