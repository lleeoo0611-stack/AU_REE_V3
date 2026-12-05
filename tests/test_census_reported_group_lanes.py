import copy
from types import SimpleNamespace
import unittest

from au_ree_v3.census_combined_resource_grid import read_published_class_grade
from au_ree_v3.census_class_section_resources import (
    read_native_class_subtotal, read_original_classified_ore, read_reaffirmed_inferred_mass,
    read_single_indicated_prospect,
)
from au_ree_v3.census_reported_group_lanes import (
    _crossfoot_facts, _magnet_in_situ_grade, read_panel_cells, _read_group, _read_ndpr_share, _reported_class_subtotal,
    _reported_dytb_approximation, read_cited_class_mass, read_classified_contained_treo, read_contained_byproduct, verify_printed_group,
)
from au_ree_v3.census_resource_compilation import (
    _compiled_magnet_context, _stated_summary_facts, read_annual_classified_resources, read_annual_resource_group, read_compilation_row, read_original_inferred_row,
    read_peer_magnet_total, read_stated_contained_summary, reconcile_peer_dytb_grade,
)
from au_ree_v3.census_resource_quantity_lanes import grade_weight_envelope, read_magnet_assay_lanes
from au_ree_v3.documents import PDFDocument

SHA = "d" * 64


def ref(page, number, quote, **kw):
    return {"page": page, "locator": f"PDF page {page}, line {number}", "quote": quote, **kw}


def parent(scope, witness, **kwargs):
    proof = {**witness, "sha256": SHA, "locator": witness.get("entry_locator", witness["locator"])}
    return {"scope": scope, "category": "TOTAL", "statement_id": "example-statement",
            "basis": "TREO", "raw_unit": "ppm", "material": "WHOLE_ORE", "evidence": proof, **kwargs}


def row(*terms):
    return "".join(term.ljust(19) for term in terms).rstrip()


class ReportedGroupLanesTests(unittest.TestCase):
    def test_peer_dytb_checks_source_denominator_and_printed_precision(self):
        self.assertEqual(reconcile_peer_dytb_grade("960", "0.96", ("840", "120"), "ppm"), ("959.5", "960.5"))
        self.assertEqual(reconcile_peer_dytb_grade("99", "2.6", ("0.3", "0.08"), "% of TREO"), ("98.5", "99.5"))
        for args in (("99", "2.6", ("0.3", "0.08"), "ppm"), ("120", "2.6", ("0.3", "0.08"), "% of TREO"),
                     ("840", "0.96", ("840",), "ppm"), ("960", "0.96", ("840", "120"), "% of concentrate")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                reconcile_peer_dytb_grade(*args)

    def test_repeated_header_requires_a_pinned_locator_and_matching_unit(self):
        caption = "Table 1: Scoped Mineral Resource"
        pdf = PDFDocument(SHA, ("\n".join((caption, row("Category", "TREO", "TREO"), row("", "%", "t"),
                                         row("Total", "0.96", "70,500"))),), "fixture")
        panel = {"anchor": ref(1, 1, caption), "anchor_end": 1, "tiers": [2, 3], "alignment": "NEAREST_HEADER"}
        with self.assertRaises(ValueError):
            read_panel_cells(pdf, panel, "Total", 4, (("TREO", "%"),))
        panel["heading_locators"] = {"TREO": "PDF page 1, line 2, columns 20-23"}
        self.assertEqual(read_panel_cells(pdf, panel, "Total", 4, (("TREO", "%"),))["TREO"]["literal"], "0.96")
        with self.assertRaises(ValueError):
            read_panel_cells(pdf, panel, "Total", 4, (("TREO", "t"),))

    def test_annual_panel_binds_scope_cutoff_and_separate_or_inline_group_readings(self):
        company = "Example Resources Ltd (ASX:EXR)"
        section = "Alpha - Northern Project"
        caption = "Example Deposit REE Mineral Resource Estimate in accordance with the JORC (2012) Code"
        cutoff = "Rare Earth Mineral Resources reported above a cut-off grade of 200 ppm TREO-Ce"
        panel = (section, caption, row("JORC", "Tonnes", "TREO", "Pr6O11", "Nd2O3", "Dy2O3", "Tb4O7"),
                 row("Classification", "Mt", "ppm", "ppm", "ppm", "ppm", "ppm"),
                 row("Indicated", "7.7", "480", "13", "59", "25", "3.8"),
                 row("Inferred", "7.3", "500", "16", "68", "23", "3.6"),
                 row("Total", "15.0", "490", "15", "64", "24", "3.7"),
                 row("MREO", "", "", "", "Pr-Nd"), row("", "", "", "", "", "Dy-Tb 27.7ppm"),
                 row("22.5%", "", "", "", "79ppm"), cutoff)
        pin = {"issuer": ref(1, 1, company, line=1), "parent": ref(2, 1, section, line=1),
               "caption": ref(2, 2, caption, line=2), "cutoff": ref(2, 11, cutoff, line=11),
               "tiers": [3, 4], "rows": [5, 6, 7],
               "aggregates": {"ndpr": {"heading": [8, "Pr-Nd"], "row": 10, "unit": "ppm"},
                              "hree_dytb": {"heading": [9, "Dy-Tb"], "row": 9, "unit": "ppm"}}}
        project = SimpleNamespace(name="Northern Project — Example Deposit resource scope",
                                  listing_code="EXR", developer="Example Resources")

        def read(lines=panel, registered=project, field="ndpr"):
            pdf = PDFDocument(SHA, (company, "\n".join(lines)), "fixture")
            return read_annual_resource_group(pdf, pin, registered, field)

        value, precision, span, details = read()
        self.assertEqual((value, precision, span.text), ("79", ("78.5", "79.5"), "79ppm"))
        self.assertEqual(details["cutoff"]["analyte"], "TREO-Ce")
        self.assertEqual(details["class_rows"]["Inferred"]["Tonnes"]["literal"], "7.3")
        for before, after in (("79ppm", "89ppm"), ("79ppm", "79%"), ("15.0", "20.0"),
                              ("Inferred", "Exploration Target"), ("Pr6O11", "Pr2O3"),
                              (cutoff, "No cut-off applied")):
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                read(tuple(line.replace(before, after) for line in panel))
        with self.assertRaises(ValueError):
            read(registered=SimpleNamespace(**{**vars(project), "name": "Northern Project — Other Deposit resource scope"}))
        value, precision, span, details = read(field="hree_dytb")
        self.assertEqual((value, precision, span.text), ("27.7", ("27.65", "27.75"), "Dy-Tb 27.7ppm"))
        self.assertEqual((details["group_header"]["text"], details["group_unit"]["text"]), ("Dy-Tb", "ppm"))
        for substitute in ("Dy-Tb 27.7%", "Dy-Tb 28.8ppm", "HREO 27.7ppm", "Dy-Tb 27.7ppm  Dy-Tb 27.7ppm"):
            with self.subTest(substitute=substitute), self.assertRaises(ValueError):
                read(tuple(line.replace("Dy-Tb 27.7ppm", substitute) for line in panel), field="hree_dytb")
        shifted = (*panel[:8], "Dy-Tb 27.7ppm", *panel[9:])
        with self.assertRaises(ValueError):
            read(shifted, field="hree_dytb")
        classified = read_annual_classified_resources(PDFDocument(SHA, (company, "\n".join(panel)), "fixture"), pin, project)
        native = classified["class_rows"]
        self.assertEqual((native["Indicated"]["TREO"]["literal"], native["Inferred"]["Tonnes"]["literal"]), ("480", "7.3"))
        original = PDFDocument(SHA, (company, "\n".join(panel)), "fixture")
        component = read_annual_classified_resources(original, pin, project, oxides=("Pr6O11", "Tb4O7"))
        self.assertEqual({role: lanes["Pr6O11"]["literal"] for role, lanes in component["class_rows"].items()},
                         {"Indicated": "13", "Inferred": "16", "Total": "15"})
        self.assertEqual(component["class_rows"]["Total"]["Tb4O7"]["unit"]["text"], "ppm")
        for names in (("Sc2O3",), ("Tb4O7", "Tb4O7"), ("La2O3",)):
            with self.subTest(oxides=names), self.assertRaises(ValueError):
                read_annual_classified_resources(original, pin, project, oxides=names)
        wrong_total = tuple(line.replace("490", "590") for line in panel)
        with self.assertRaisesRegex(ValueError, "grades do not reconcile"):
            read_annual_classified_resources(PDFDocument(SHA, (company, "\n".join(wrong_total)), "fixture"), pin, project)
        extra_class = (*panel[:4], row("Measured", "0.1", "490"), *panel[4:])
        extra_pin = {**pin, "cutoff": ref(2, 12, cutoff, line=12), "rows": [6, 7, 8]}
        with self.assertRaisesRegex(ValueError, "whole printed partition"):
            read_annual_classified_resources(PDFDocument(SHA, (company, "\n".join(extra_class)), "fixture"), extra_pin, project)

    def test_declared_ndpr_byproduct_uses_selected_original_resource_and_oxides(self):
        title = "Table 1: Eastern Block Inferred Mineral Resource estimates - October 2025"
        amounts = row("7.23", "102", "538", "104")
        factors = "Table 7: Gallium and rare earth element oxide conversion factors"
        model = "The Mineral Resource estimates derived from the Eastern Block resource model are presented in Table 1."
        cutoff = "These estimates have been derived by applying a 70g/t Ga2O3 grade threshold to individual model cells."
        material = "The reported Mineral Resource is limited to material located within model cells flagged as oxide or transition zone."
        role = ("The TREO grades for material included in the Ga2O3 Mineral Resource are also reported for consideration "
                "as a by-product. The combined NdPr oxide grades are also reported.")
        pages = ("\n".join((title, row("Tonnage (Mt)", "Ga2O3 (ppm)", "TREO (ppm)", "NdPr (ppm)"), amounts)),
                 "\n".join((factors, "Oxide Conversion factor Oxide Conversion factor",
                            "Pr6O11 1.208 Er2O3 1.143", "Nd2O3 1.166 Tm2O3 1.142")),
                 "\n".join((model, cutoff, material, role)))
        caption = ref(1, 1, title)
        pin = {"source_sha256": SHA, "scope": title, "parent_field": "inf_treo_grade", "field": "ndpr",
               "relationship": "DECLARED_BYPRODUCT", "caption": {**caption, "line": 1},
               "parent": ref(1, 3, "7.23 102 538 104", entry_locator="PDF page 1, line 3, columns 39-41"),
               "lane": {"heading": (2, "NdPr (ppm)"), "row": 3, "unit": "ppm"}, "factor_rows": (3, 4),
               "declaration": {"factors": {**ref(2, 1, factors), "line": 1},
                               "Pr6O11": {**ref(2, 3, "Pr6O11 1.208 Er2O3 1.143"), "line": 3},
                               "Nd2O3": {**ref(2, 4, "Nd2O3 1.166 Tm2O3 1.142"), "line": 4},
                               "model": ref(3, 1, model), "cutoff": ref(3, 2, cutoff),
                               "material": ref(3, 3, material), "role": ref(3, 4, role)}}
        selected = parent(title, pin["parent"], raw_value="538")
        selected["category"] = "INFERRED_ONLY"
        selected["evidence"]["metadata"] = {"temporal_decision_id": "eligible"}
        entries = {"inf_treo_grade": [selected],
                   "mre_date": [{"statement_id": selected["statement_id"], "statement_date": "2025-10",
                                 "evidence": {**caption, "sha256": SHA}}],
                   "mre_cutoff": [{"statement_id": selected["statement_id"], "scope": title,
                                   "evidence": {"sha256": SHA, "metadata": {"table_reference": caption,
                                       "temporal_decision_id": "eligible",
                                       "cutoff": {"amount": "70", "unit": "g/t", "analyte": "Ga2O3"}}}}]}

        def read(views, selection=entries):
            return _read_group(PDFDocument(SHA, views, "fixture"), selection, pin)

        result = read(pages)
        self.assertEqual(result[2][0], "104")
        self.assertEqual(result[3][3]["bound_estimate_date"], "2025-10")
        self.assertIsNone(read((pages[0], pages[1] + "\nPr2O3 1.171 Y2O3 1.27", pages[2])))
        self.assertIsNone(read((pages[0], pages[1], pages[2].replace("70g/t", "60g/t"))))
        self.assertIsNone(read(pages, {**entries, "mre_date": []}))
        self.assertIsNone(read(pages, {**entries, "inf_treo_grade": [{**selected, "material": "CONCENTRATE"}]}))

    def test_native_subtotal_keeps_approximation_and_rejects_other_table_or_cutoff(self):
        caption = "The Example Mineral Resource Estimate is reported at a cut-off grade of 300 ppm TREO"
        dry = "Mineral Resource tonnages are reported on a dry basis."
        summary = "Measured and Indicated Mineral Resources total approximately 12.501 Mt, representing 56% of the resource."
        lines = [caption, row("Classification", "Tonnes (Mt)"), row("Measured", "5.00"), row("Indicated", "7.50"),
                 row("Inferred", "10.00"), row("Total", "22.50"), dry, "", summary]
        pin = {"caption": ref(1, 1, caption), "dry_basis": ref(1, 7, dry), "summary": ref(1, 9, summary),
               "header_line": 2, "rows": [3, 4, 5, 6]}
        selected = {"page": 1, "quote": "Total 22.50", "locator": "PDF page 1, line 6, columns 20-24; whole resource"}

        def read(text, profile=pin, selected_total=selected, cutoff=("300", "ppm", "TREO")):
            return read_native_class_subtotal(PDFDocument(SHA, ("\n".join(text),), "fixture"), profile, selected_total, cutoff)

        number, approximate, interval, anchor, details = read(lines)
        self.assertEqual((number, approximate, interval, anchor["locator"]), ("12.501", True, ("12.5005", "12.5015"),
                                                                                 "PDF page 1, line 9"))
        self.assertEqual(details["classification_masses"]["Indicated"]["number"], "7.50")
        with self.assertRaises(ValueError):
            read(lines, cutoff=("600", "ppm", "TREO"))
        with self.assertRaises(ValueError):
            read(lines, selected_total={**selected, "quote": "Total 23.50"})
        with self.assertRaises(ValueError):
            read(lines[:7] + ["Table 2: higher grade subset"] + lines[8:])
        bad_summary = summary.replace("12.501", "13.500")
        with self.assertRaises(ValueError):
            read(lines[:8] + [bad_summary], {**pin, "summary": ref(1, 9, bad_summary)})

    def test_compilation_binds_the_printed_contained_treo_column(self):
        heading = "Mineral resource compilation"
        rounding = "Resource estimates have been rounded"
        lines = (heading, row("", "", "", "Resources", "Av. grade", "Contained", "Resource"),
                 row("", "", "", "(Mt)", "(% TREO)", "TREO (kt)", "date"),
                 row("Example", "Scoping", "Example Minerals", "41.60", "0.20", "83", "30/09/2021"), rounding)
        spec = {"anchors": [ref(1, 1, heading), ref(1, 5, rounding)], "project_label": "Example",
                "owner": "Example Minerals", "page": 1, "header": 2, "unit": 3, "row": 4}
        raw = "\n".join(lines)
        numbers, lanes = read_compilation_row(PDFDocument(SHA, (raw,), "fixture"), spec)
        self.assertEqual(numbers, ("41.60", "0.20", "83", "30/09/2021"))
        self.assertEqual(lanes[2]["unit"]["text"], "TREO (kt)")
        for incorrect in (raw.replace("TREO (kt)", "NdPr (kt)"),
                          raw.replace("Example Minerals", "Another Publisher"),
                          raw.replace(rounding, "Historical reserves")):
            with self.assertRaises(ValueError):
                read_compilation_row(PDFDocument(SHA, (incorrect,), "fixture"), spec)

    def test_annual_table_requires_inferred_only_and_exact_cutoff(self):
        title = "Table 2 – Example JORC 2012 Mineral Resources. Lower cut-off grade is 700ppm Nb2O5"
        grid = "\n".join((row("Inferred", "M tonnes", "TREO %"), row("Total", "41.6", "0.20"), title))
        spec = {"page": 1, "header": 1, "row": 2, "caption_line": 3, "caption": title}
        values, cutoff, evidence = read_original_inferred_row(PDFDocument(SHA, (grid,), "fixture"), spec)
        self.assertEqual((values, cutoff["amount"], evidence["classification"]["text"]),
                         (["41.6", "0.20"], "700", "Inferred"))
        for incorrect in (grid.replace("Inferred", "Indicated"), grid.replace("700ppm", "400ppm")):
            with self.assertRaises(ValueError):
                read_original_inferred_row(PDFDocument(SHA, (incorrect,), "fixture"), spec)

    def test_peer_magnet_total_requires_compatible_edition_and_four_component_grades(self):
        caption = "Table 1: Mineral Resource"
        basis = "MREO = Nd2O3 + Pr6O11 + Tb4O7 + Dy2O3; printed aggregate."
        primary = ("Selected estimate", row("", "Tonnes", "TREO*", "Pr6O11", "Nd2O3", "Dy2O3", "Tb4O7"),
                   row("", "Mt", "ppm", "ppm", "ppm", "ppm", "ppm"), "600", "Indicated +",
                   row("Total", "230", "1178", "55", "193", "22", "4.0"), "Inferred", caption)
        peer = ("Peer compilation", row("", "", "", "", "", "Tonnage", "TREO", "MREO"),
                row("", "", "", "", "", "", "", "", "Cut-off", "Source"),
                row("", "", "", "", "", "Mt", "ppm", "ppm"),
                row("Example", "", "", "", "", "", "", "", "600 ppm", "https://example.org/"),
                row("ASX: EX", "Example Resource", "Australia", "JORC 2012", "8 Oct 2024 Inferred"),
                row("Limited", "", "", "", "", "", "", "", "TREO", "original.pdf"),
                row("Total", "", "", "", "", "230", "1,178", "274"), basis)
        def panel(title, tiers):
            return {"anchor": ref(1, 1, title), "anchor_end": 1, "tiers": tiers}
        pin = {"publication_upper_bound": "2024-10-08", "original": {
            "url": "https://example.org/original.pdf", "caption": ref(1, 8, caption, line=8), "row": 6,
            "cutoff": ref(1, 4, "600", line=4), "panel": panel(primary[0], [2, 3])}, "comparison": {
            "panel": panel(peer[0], [2, 4]), "row": 8,
            "identity": ref(1, 6, "ASX: EX Example Resource Australia JORC 2012 8 Oct 2024 Inferred"),
            "cutoff_header": ref(1, 3, "Cut-off Source", line=3), "basis": ref(1, 9, basis)}}
        cutoff = {"kind": "GRADE", "amount": "600", "unit": "ppm", "analyte": "TREO", "operator": ""}

        def read(original_lines=primary, peer_lines=peer):
            original = PDFDocument(SHA, ("\n".join(original_lines),), "fixture")
            comparison = PDFDocument("f" * 64, ("\n".join(peer_lines),), "fixture")
            return read_peer_magnet_total(original, comparison, pin, cutoff)

        self.assertEqual(read()[:2], ("274", ("273.5", "274.5")))
        for line, before, after in ((6, "original.pdf", "different.pdf"), (4, "600 ppm", "700 ppm"),
                                    (7, "1,178", "1,177"), (7, "274", "310"), (8, "Tb4O7", "Tb2O3")):
            with self.subTest(before=before), self.assertRaises(ValueError):
                revised = list(peer)
                revised[line] = revised[line].replace(before, after)
                read(peer_lines=revised)
        with self.assertRaises(ValueError):
            read(original_lines=primary[:4] + ("Measured +",) + primary[5:])

    def test_peer_magnet_rejects_unselected_scope_or_publication_bound(self):
        decision = SimpleNamespace(decision_id="eligible")
        caption = ref(1, 8, "Table 1: Mineral Resource")
        cutoff = {"amount": "600", "unit": "ppm", "analyte": "TREO"}
        scope = parent(caption["quote"], caption)
        scope["evidence"]["metadata"] = {"temporal_decision_id": decision.decision_id}
        threshold = {"statement_id": scope["statement_id"], "evidence": {"metadata": {"cutoff": cutoff}}}
        effective = copy.deepcopy(threshold)
        effective["context"] = {"effective_date_upper_bound": "2024-10-08"}
        effective["evidence"]["metadata"]["matching_rendition"] = {"sha256": SHA}
        entries = {"mre_scope": [scope], "mre_cutoff": [threshold], "mre_date": [effective]}
        pin = {"scope": scope["scope"], "publication_upper_bound": "2024-10-08", "original": {"caption": caption}}
        self.assertEqual(_compiled_magnet_context(entries, pin, {"sha256": SHA}, decision), (scope, cutoff))
        with self.assertRaises(ValueError):
            _compiled_magnet_context(entries, {**pin, "publication_upper_bound": "2024-10-09"}, {"sha256": SHA}, decision)
        with self.assertRaises(ValueError):
            _compiled_magnet_context(entries, pin, {"sha256": "e" * 64}, decision)

    def test_stated_summary_reconciles_quantity_precision_scope_and_species(self):
        original = "Table 2: Example Mineral Resource as at 12 December 2016"
        summary = "Table 5: Stated Mineral Resources and specialist rounding"
        cutoff = "No cut-off grade has been applied to the estimate."
        basis = "TREO is the sum of all rare earth oxides excluding Y2O3."
        attribution = "Source: Specialist analysis"
        scope = "Table 5 summarises the Mineral Resource stated above."
        rounding = "Rounding errors may occur."
        first = "\n".join((original, row("Classification", "Tonnes", "TREO"), row("", "(Mt)", "(%)"),
                           row("Measured", "42.81", "0.74"), row("Indicated", "0"),
                           row("Inferred", "32.37", "0.74"), row("Total", "75.18", "0.74"), cutoff, basis))
        second = "\n".join((scope, summary, row("Mineral Resource", "Tonnage", "TREO1", "Contained"),
                            row("Category", "(Mt)", "(ppm)", "TREO (t)"),
                            row("Measured", "42.8", "7,400", "316,720"), "Indicated",
                            row("Inferred", "32.4", "7,400", "239,760"), row("Total", "75.2", "7,400", "556,480"),
                            attribution, rounding, basis))
        spec = {
            "source_sha256": SHA, "statement_date": "2016-12-12", "indicated_lines": [5, 6],
            "original": {"anchor": ref(1, 1, original), "anchor_end": 1, "tiers": [2, 3], "rows": [4, 6, 7]},
            "summary": {"anchor": ref(2, 2, summary), "anchor_end": 2, "tiers": [3, 4], "rows": [5, 7, 8],
                        "unit_labels": {"Contained": "TREO (t)"}},
            "witnesses": {"asset": ref(2, 1, scope), "reporter": ref(2, 9, attribution), "rounding": ref(2, 10, rounding),
                          "cutoff": ref(1, 8, cutoff), "source_definition": ref(1, 9, basis),
                          "summary_definition": ref(2, 11, basis)},
        }

        def read(before=first, after=second, pin=spec):
            return read_stated_contained_summary(PDFDocument(SHA, (before, after), "fixture"), pin)

        classes, witnesses = read()
        self.assertEqual(classes["Inferred"][1]["Contained"]["literal"], "239,760")
        self.assertEqual(witnesses["summary_definition"]["quote"], basis)
        edition = {"sha256": SHA, "final_url": "https://example.com/report.pdf"}
        temporal = SimpleNamespace(decision_id="exact-edition", publication_date="2020-07-29")
        inferred = classes["Inferred"][0]
        entries = {}
        for field, header, unit in (("inf_ore_mt", "Tonnes", "Mt"), ("inf_treo_grade", "TREO", "%")):
            lane = inferred[header]
            entries[field] = [parent(original, {"locator": lane["value"]["locator"], "metadata": {
                "temporal_decision_id": temporal.decision_id}}, category="INFERRED_ONLY", raw_unit=unit,
                raw_value=lane["literal"], statement_date=spec["statement_date"], material="Reported resource")]

        def project(displayed, before=first, after=second):
            survey = SimpleNamespace(document=lambda _: PDFDocument(SHA, (before, after), "fixture"))
            return list(_stated_summary_facts(displayed, spec, edition, survey, temporal))

        inferred_mass, measured_mass, measured_grade, measured_ore = project(entries)
        column, value, proof, context = measured_mass
        self.assertEqual((column, value, context["category"]), ("mi_treo_kt", "316.720", "MEASURED_ONLY"))
        self.assertEqual((proof["page"], proof["quote"], context["raw_unit"]), (2, "316,720", "t"))
        self.assertEqual([item["quote"] for item in proof["metadata"]["reported_resource_summary"]["indicated_rows"]],
                         ["Indicated 0", "Indicated"])
        self.assertEqual(context["statement_id"], "example-statement")
        self.assertEqual(context["material"], "Reported resource")
        self.assertEqual(measured_grade[:2], ("mi_treo_grade", "0.74"))
        self.assertEqual((measured_grade[2]["page"], measured_grade[3]["raw_unit"]), (1, "%"))
        self.assertEqual(measured_ore[:2], ("mi_ore_mt", "42.81"))
        self.assertEqual((measured_ore[2]["page"], measured_ore[3]["category"]), (1, "MEASURED_ONLY"))
        self.assertEqual(project({**entries, "mi_treo_kt": [measured_mass]}), [inferred_mass, measured_grade, measured_ore])
        self.assertEqual(project({**entries, "inf_treo_kt": [inferred_mass]}), [measured_mass, measured_grade, measured_ore])
        bad_parent = copy.deepcopy(entries)
        bad_parent["inf_ore_mt"][0]["statement_id"] = "another-estimate"
        self.assertEqual(project(bad_parent), [])
        uncertain = second.replace("316,720", "316,730").replace("556,480", "556,490")
        with self.assertRaises(ValueError):
            project(entries, after=uncertain)
        with self.assertRaises(ValueError):
            project(entries, before=first.replace(row("Indicated", "0"), row("Indicated", "5.0")))
        for changed in (second.replace("239,760", "239,770"), second.replace("32.4", "32.5"),
                        second.replace("TREO (t)", "TREO (kt)"), second.replace("Inferred", "Indicated"),
                        second.replace("556,480", "556,481"), second.replace(attribution, "Unexpected publisher")):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                read(after=changed)
        incompatible = basis.replace("Y2O3", "CeO2")
        different_basis = copy.deepcopy(spec)
        different_basis["witnesses"]["summary_definition"]["quote"] = incompatible
        with self.assertRaises(ValueError):
            read(after=second.replace(basis, incompatible), pin=different_basis)
        with self.assertRaises(ValueError):
            read(pin={**spec, "statement_date": "2017-12-12"})

    def test_contained_byproduct_requires_native_cutoff_grade_class_and_mass(self):
        scope = "Example oxide resource"
        quote = ("Maiden JORC gallium Inferred Resource of 2.50Mt at 102g/t Ga₂O₃ using 70g/t Ga₂O₃ cut-off "
                 "(255t contained Gallium Trioxide) and 800ppm Total Rare Earth Oxides (TREOs) (2,000t of contained TREOs).")
        ore, grade = {"raw_value": "2.50"}, {"raw_value": "800"}
        threshold = {"amount": "70", "unit": "g/t", "analyte": "Ga2O3"}

        def read(text, cutoff=threshold):
            document = PDFDocument(SHA, (f"{scope}\n{text}",), "fixture")
            binding = {"summary_scope": ref(1, 1, scope), "quantity": ref(1, 2, text)}
            return read_contained_byproduct(document, binding, ore, grade, cutoff)

        raw, (value, *_), *_ = read(quote)
        self.assertEqual((raw, value), ("2,000", "2.000"))
        self.assertIsNone(read(quote, {**threshold, "amount": "60"}))
        self.assertIsNone(read(quote.replace("Inferred", "Measured")))
        self.assertIsNone(read(quote.replace("800ppm", "700ppm")))
        with self.assertRaises(ValueError):
            read(quote.replace("2,000t", "4,000t"))

    def test_ndpr_share_rejects_different_estimate_rows_cutoffs_dates_and_oxide_bases(self):
        original_title = "Table 1. Example Mineral Resource Estimate, P2O5≥2.5%"
        selected_title = "Table 7-1: Example Mineral Resource Estimate – Global (P2O5 ≥ 2.5%)"
        denominator = (
            "2. TREO (ppm) includes: Light Rare Earth Oxides (LREO): La2O3, CeO2, Pr6O11, Nd2O3; "
            "and Heavy Rare Oxides (HREO): Sm2O3, Eu2O3, Gd2O3, Tb4O7, Dy2O3, Ho2O3, Er2O3, "
            "Tm2O3, Yb2O3, Lu2O3; + Y2O3"
        )
        claim = "High-value NdPr content represents an excellent 22% of total contained TREO."
        context = "The amount of contained TREO is 1.6Mt with 360Kt of contained NdPr oxide."
        declaration = "ASX Release 1 May 2023"
        cited = "The updated Mineral Resource Estimate was announced by RareX on 1 May 2023."
        labels = ("Tonnes", "P2O5", "TREO + Y2O3", "HREO", "Nd2O3", "Pr6O11", "Nb2O5", "Sc2O3", "ThU")
        values = (("Indicated", "66.6", "6.8", "5010", "290", "850", "250", "830", "90", "90"),
                  ("Inferred", "452.7", "4.2", "2900", "170", "490", "140", "550", "60", "40"),
                  ("Total", "519.3", "4.6", "3170", "190", "540", "160", "580", "70", "50"))
        original_grid = "\n".join((original_title, row("COMBINED", *labels),
                                   row("Classification", "(Mt)", "(%)", *("(ppm)",) * 7),
                                   *(row(*part) for part in values), denominator))
        selected_grid = "\n".join((cited, selected_title, row("", *labels[:2], "TREO +", *labels[3:]), "Classification",
                                   row("", "(Mt)", "(%)", "Y2O3 (ppm)", *("(ppm)",) * 6),
                                   *(row(*part) for part in values)))
        report = "\n".join((declaration, claim, context))
        pins = {"scope": selected_title, "claim": ref(1, 2, claim), "oxide_context": ref(1, 3, context),
                "treo_basis": ref(2, 7, denominator), "original_day": ref(1, 1, declaration), "restatement_date": ref(1, 1, cited),
                "original_panel": {"anchor": ref(2, 1, original_title), "anchor_end": 1, "tiers": (2, 3), "rows": (4, 6)},
                "selected_panel": {"anchor": ref(1, 2, selected_title), "anchor_end": 2, "tiers": (3, 5), "rows": (6, 8)}}
        original = PDFDocument(SHA, (report, original_grid), "native-layout")
        selected = PDFDocument("c" * 64, (selected_grid,), "native-layout")
        result = _read_ndpr_share(original, selected, pins, "2023-05-01")
        self.assertEqual((result[0], result[2]), ("22", ("21.5", "22.5")))
        grade, mass, evidence = read_published_class_grade(original, selected, pins, "2023-05-01", "Indicated")
        self.assertEqual((grade["text"], mass["text"], len(evidence["treo_members"])), ("5010", "66.6", 15))
        self.assertEqual(evidence["classification_rows"], ["Indicated", "Inferred", "Total"])
        grade, mass, evidence = read_published_class_grade(original, selected, pins, "2023-05-01", "Inferred")
        self.assertEqual((grade["text"], mass["text"]), ("2900", "452.7"))
        self.assertEqual(evidence["source_inferred"]["Tonnes"], mass)
        for before, after in (("452.7", "452.8"), ("Y2O3 (ppm)", "Y2O3 (%)"), ("≥ 2.5%", "≥ 3.5%"),
                              ("1 May 2023", "25 January 2024")):
            with self.subTest(after=after), self.assertRaises(ValueError):
                changed = PDFDocument("c" * 64, (selected_grid.replace(before, after),), "native-layout")
                _read_ndpr_share(original, changed, pins, "2023-05-01")
            with self.subTest(after=after), self.assertRaises(ValueError):
                read_published_class_grade(original, changed, pins, "2023-05-01", "Inferred")
        with self.assertRaises(ValueError):
            wrong_source = PDFDocument(SHA, (report, original_grid.replace("+ Y2O3", "excluding Y2O3")), "native-layout")
            _read_ndpr_share(wrong_source, selected, pins, "2023-05-01")
        mixed_definition = denominator.replace("La2O3", "Sc2O3")
        mixture = PDFDocument(SHA, (report, original_grid.replace(denominator, mixed_definition)), "native-layout")
        with self.assertRaises(ValueError):
            read_published_class_grade(mixture, selected, {**pins, "treo_basis": ref(2, 7, mixed_definition)}, "2023-05-01", "Inferred")

    def test_parallel_magnet_lanes_require_each_oxide_and_their_original_units(self):
        caption = "Table 2: Example Magnet Rare Earth assemblage at 1% Cut-off; for full results refer to Appendix 1."
        heading = row("JORC", "Tonnes", "HM Grade", "TREO", "Pr6O11", "", "Nd2O3", "", "Tb4O7", "", "Dy2O3", "", "TREO")
        units = row("Category", "Mt", "%", "% of HM", "ppm", "% TREO", "ppm", "% TREO", "ppm", "% TREO", "ppm", "% TREO", "ppm")
        total = row("Total", "620", "2.2", "2.7", "25", "4.2%", "84", "14.3%", "2", "0.4%", "14", "2.5%", "584")
        pins = {"header_row": 3, "unit_row": 4, "total_row": 5}
        raw = "\n".join((caption, "", heading, units, total))
        species, values = read_magnet_assay_lanes(PDFDocument(SHA, (raw,), "native-layout"), pins, ref(1, 1, caption))
        self.assertEqual(species, ("Pr6O11", "Nd2O3", "Tb4O7", "Dy2O3"))
        self.assertEqual([values[n].text for n in (4, 6, 8, 10, 12)], ["25", "84", "2", "14", "584"])
        inferred = row("Inferred", "410", "2.1", "2.5", "22", "4.2%", "76", "14.3%", "2", "0.4%", "13", "2.5%", "532")
        combined = PDFDocument(SHA, ("\n".join((caption, "", heading, units, inferred, total)),), "native-layout")
        resolved, row_values = read_magnet_assay_lanes(combined, {**pins, "total_row": 6}, ref(1, 1, caption),
                                                  row=5, category="Inferred")
        self.assertEqual(resolved, species)
        self.assertEqual((row_values[3].text, row_values[-1].text), ("2.5", "532"))
        with self.assertRaises(ValueError):
            read_magnet_assay_lanes(combined, {**pins, "total_row": 6}, ref(1, 1, caption), row=6, category="Inferred")
        for text in (raw.replace("Tb4O7", "Tb2O3"), raw.replace("ppm", "t", 1),
                     raw.replace("\n\n", "\nTable 3: Ore Reserve\n"), raw.replace("2.5%", "      2.5%")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                read_magnet_assay_lanes(PDFDocument(SHA, (text,), "native-layout"), pins, ref(1, 1, caption))

    def test_class_grade_weight_envelope_preserves_component_precision(self):
        from decimal import Decimal

        low, high = grade_weight_envelope(("0.1", "4.9"), ("0.91", "1.13"))
        self.assertLess(low, Decimal("1.13"))
        self.assertGreater(high, Decimal("1.13"))
        self.assertGreater(low, Decimal("1.04"))
        with self.assertRaises(ValueError):
            grade_weight_envelope(("0", "4.9"), ("0.91", "1.13"))

    def test_indicated_prospect_requires_exhaustive_original_class_rows(self):
        caption = "Table 1: Example Mineral Resource by prospect at 1,000ppm TREO cut off grade"
        raw = "\n".join((caption, row("", "", "Tonnes"), row("Prospect", "Category"), row("", "", "(Mt)"),
                          row("East", "Indicated", "119"), row("West", "Inferred", "563"),
                          "Indicated", row("Total", "", "682"), "& Inferred"))
        pin = {"caption": ref(1, 1, caption), "caption_line": 1, "header_lines": (2, 3, 4), "total_row": 8}
        total = {"page": 1, "quote": "Total 682", "locator": "PDF page 1, line 8, columns 39-41"}

        def read(page, cutoff=("1000", "ppm", "TREO")):
            return read_single_indicated_prospect(PDFDocument(SHA, (page,), "fixture"), pin, total, cutoff)

        ore, bounds, proof = read(raw)
        self.assertEqual((ore["text"], bounds), ("119", ("118.5", "119.5")))
        self.assertEqual(len(proof["classified_prospect_rows"]), 2)
        for changed in (raw.replace("Inferred           563", "Indicated          563"),
                        raw.replace("563", "502"), raw.replace("& Inferred", "& Measured")):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                read(changed)
        with self.assertRaises(ValueError):
            read(raw, ("900", "ppm", "TREO"))

    def test_reaffirmed_inferred_mass_requires_same_estimate_and_rounded_partition(self):
        citation = "The Company released its Example Mineral Resource in January 2024."
        claims = "It reports an Indicated Resource of 119Mt @ 1,632ppm TREO and an Inferred Resource of 563Mt @ 1,275ppm TREO."
        reference = {**ref(1, 1, ""), "locator": "PDF page 1, lines 1-2",
                     "citation": "The Company released its Example Mineral Resource in {month}"}
        rows = [
            {"category": {"text": "Inferred"}, "ore": {"text": token}} for token in ("276", "21", "126", "94", "45")
        ]
        details = {"native_total": {"text": "682"}, "classified_prospect_rows": rows}

        def read(claim, day="2024-01-07"):
            pdf = PDFDocument(SHA, (f"{citation}\n{claim}",), "fixture")
            return read_reaffirmed_inferred_mass(pdf, reference, day, {"text": "119"}, details)

        self.assertEqual(read(claims)[:2], ("563", ("562.5", "563.5")))
        for wrong in ("560", "1,275"):
            with self.assertRaises(ValueError):
                read(claims.replace("563", wrong))
        with self.assertRaises(ValueError):
            read(claims, "2024-02-07")
        with self.assertRaises(ValueError):
            read(claims.replace("119Mt", "120Mt"))

    def test_original_inferred_mass_requires_same_table_date_and_cutoff(self):
        title = "Table 1: Example global Mineral Resource"
        date_note = "The effective date of the Mineral Resource estimate is 13 May 2026."
        cutoff_note = "The model lies above a 0.25% Nb2O5 cut-off grade."
        table = [title, row("Resource Category", "Tonnes (Mt)", "Nb2O5 (%)"), row("Inferred", "130", "0.7"),
                 date_note, cutoff_note, "Table 2: High-grade subset", row("Inferred", "21", "2.0")]
        pin = {"page": 1, "header": 2, "row": 3, "notes_end": 5,
               "caption": {**ref(1, 1, title), "line": 1}, "cutoff": {**ref(1, 5, cutoff_note), "line": 5},
               "effective": {**ref(1, 4, date_note), "line": 4}}
        cutoff = {"amount": "0.25", "analyte": "Nb2O5", "kind": "GRADE", "operator": ">", "unit": "%"}

        def read(spec=pin, threshold=cutoff, day="2026-05-13"):
            return read_original_classified_ore(PDFDocument(SHA, ("\n".join(table),), "fixture"), spec, threshold, day)

        self.assertEqual(read()[0], "130")
        with self.assertRaises(ValueError):
            read({**pin, "row": 7, "notes_end": 7})
        with self.assertRaises(ValueError):
            read(threshold={**cutoff, "analyte": "TREO"})
        with self.assertRaises(ValueError):
            read(day="2026-05-14")

    def test_published_magnet_grade_matches_signed_total_cutoff_and_whole_material(self):
        caption = "As at 22 September 2026"
        summary = "Magnet rare earth oxides (Nd, Pr, Dy, Tb) average 90 ppm, approximately 26% of the TREO basket."
        table = "Table 2: Example Mineral Resource — total reported grades at a 1,957 ppm MzEq lower cut-off grade."
        report = (summary, table, "Contained tonnes are reported in situ.", "Total Mineral Resource: 379.4 Mt Grade Contained tonnes",
                  "Magnet REO (MagREO) 90 ppm 34,000")
        native = (caption, row("Class", "Tonnes", "Magreo"), row("", "(000)", "(ppm)"), row("Total", "379,421", "90"))
        parent_anchor = ref(2, 1, caption)
        pin = {"report_table": ref(1, 2, table), "material": ref(1, 3, report[2]), "report_total": ref(1, 4, report[3]),
               "reported_row": ref(1, 5, report[4]), "primary_panel": {"anchor": parent_anchor, "anchor_end": 1, "tiers": (2, 3)},
               "primary_total_row": 4}
        cutoff = {"metadata": {"cutoff": {"amount": "1,957", "unit": "ppm", "analyte": "MzEq"},
                               "table_reference": parent_anchor}}
        pages = ("\n".join(report), "\n".join(native))
        result = _magnet_in_situ_grade(PDFDocument(SHA, pages, "native-layout"), pin, parent_anchor, ref(1, 1, summary), cutoff)
        self.assertEqual(result[:5], ("90", "90", "ppm", "ppm", "WHOLE_ORE"))
        for before, after in (("379,421", "379,000"), ("90", "95"), ("(ppm)", "(%)")):
            with self.subTest(after=after), self.assertRaises(ValueError):
                changed = PDFDocument(SHA, (pages[0], pages[1].replace(before, after)), "native-layout")
                _magnet_in_situ_grade(changed, pin, parent_anchor, ref(1, 1, summary), cutoff)

    def test_reported_dytb_approximation_requires_identical_resource_totals_and_printed_pair(self):
        quote = "dysprosium and terbium (approximately 3% of TREO combined)"
        summary = ("The total Mineral Resource estimate of 243 Mt at 751 ppm TREO is reported here. "
                   "The Mineral Resource estimate was updated in 2026 and is summarised in Table 2.")
        caption = "Table 2 Global Mineral Resource Estimate"
        continued = "Summary of Global Mineral Resources continued"
        detailed = "Table 3 Global Mineral Resource estimate 2026"
        grid = "\n".join((caption, row("Class", "Material", "TREO", "Nd2O3", "Pr6O11"),
                          row("", "Mt", "ppm", "ppm", "ppm"), row("Total", "243", "751", "132", "35"),
                          continued, row("Class", "Dy2O3", "Tb4O7"), row("Category", "ppm", "ppm"), row("Total", "19", "4")))
        full = grid.replace(caption, detailed).replace("Total", "Grand Total")
        panels = [{"anchor": ref(page, start, label), "anchor_end": start, "tiers": (start + 1, start + 2)}
                  for page, start, label in ((2, 1, caption), (2, 5, continued), (3, 1, detailed), (3, 5, continued))]
        binding = {"parent": ref(3, 1, detailed), "panels": panels[2:], "rows": [(4, 8, "Grand Total")],
                   "dytb_approximation": {"approximation": ref(1, 1, quote), "estimate_summary": ref(1, 2, summary),
                                          "panels": panels[:2], "total_rows": (4, 8, "Total")}}
        details = {"cutoff": {"quote": "above 325 ppm TREO-CeO2"}, "row_reconciliation": {
            "Grand Total": {species: {"literal": value} for species, value in
                            (("TREO", "751"), ("Nd2O3", "132"), ("Pr6O11", "35"), ("Dy2O3", "19"), ("Tb4O7", "4"))}}}
        document = PDFDocument(SHA, (quote + "\n" + summary, grid, full), "native-layout")
        token, original, evidence = _reported_dytb_approximation(document, binding, details)
        self.assertEqual((token, original["quote"]), ("3", quote))
        self.assertEqual(evidence["reported_estimate_year"], "2026")
        for after in (grid.replace("243", "250"), grid.replace("19", "18"), grid.replace("Tb4O7", "Lu2O3")):
            with self.subTest(after=after), self.assertRaises(ValueError):
                _reported_dytb_approximation(PDFDocument(SHA, (quote + "\n" + summary, after, full), "native-layout"),
                                             binding, details)
        wrong_quote = quote.replace("3%", "13%")
        binding["dytb_approximation"]["approximation"] = ref(1, 1, wrong_quote)
        with self.assertRaises(ValueError):
            _reported_dytb_approximation(PDFDocument(SHA, (wrong_quote + "\n" + summary, grid, full), "native-layout"),
                                         binding, details)

    def test_ndpr_share_requires_matching_scope_heavy_mineral_basis_cutoff_and_printed_components(self):
        caption = "Table 6: Example Mineral Resource for MIN1"
        summary = ("The heavy mineral (HM) grade of the updated MIN1 Mineral Resource is 4.0% and includes 1.4% "
                   "total rare earth oxides (TREO), comprising 18.2% neodymium/praseodymium (NdPr) oxide.")
        basis = "% of Total HM"
        cutoff = "Mineral Resource reported above a cut-off grade of 1.0% total HM."
        grid = "\n".join((caption, "   " + basis, row("Class", "Pr6O11", "Nd2O3", "TREO"),
                          row("Total", "0.055", "0.20", "1.4"), cutoff))
        binding = {
            "source_sha256": SHA, "parent_field": "mre_scope", "scope": caption, "category": "TOTAL",
            "quantity": "HM_NDPR_SHARE_OF_TREO", "parent": ref(2, 1, caption), "definition": ref(1, 1, summary),
            "shared_unit": ref(2, 2, basis), "cutoff": ref(2, 5, cutoff), "heading_line": 3, "total_row": 4,
        }
        entries = {
            "mre_scope": [parent(caption, binding["parent"])], "mre_cutoff": [parent(caption, binding["cutoff"])],
            "mre_date": [parent(caption, binding["parent"], statement_date="2025-12-31")],
        }
        document = PDFDocument(SHA, (summary, grid), "native-layout")
        result = _crossfoot_facts(document, entries, binding)[2]
        self.assertEqual((result[0], result[2]), ("18.2", ("18.15", "18.25")))
        self.assertEqual(result[3]["bound_estimate_date"], "2025-12-31")
        for before, after in (("0.20", "0.30"), (basis, "% of ore"), ("Total", "Inferred")):
            changed_grid = grid.replace(before, after) if before != "Total" else grid.replace(row("Total", "0.055", "0.20", "1.4"),
                                                                                  row("Inferred", "0.055", "0.20", "1.4"))
            with self.subTest(after=after), self.assertRaises(ValueError):
                _crossfoot_facts(PDFDocument(SHA, (summary, changed_grid), "native-layout"), entries, binding)
        changed_binding = {**binding, "definition": ref(1, 1, summary.replace("MIN1", "MIN2"))}
        with self.assertRaises(ValueError):
            _crossfoot_facts(PDFDocument(SHA, (changed_binding["definition"]["quote"], grid), "native-layout"), entries, changed_binding)
        with self.assertRaises(ValueError):
            _crossfoot_facts(document, {**entries, "mre_cutoff": []}, binding)

    def test_reported_class_subtotal_checks_class_units_cutoff_and_estimate_scope(self):
        caption = "Table 1: Updated Example Mineral Resource Estimate by classification at a 300ppm TREO lower cut-off grade."
        summary = "Measured and Indicated Resources total 15.4Mt @ 500ppm TREO."
        citation = "1 Refer ASX Announcement dated 3 October 2026."
        binding = {"caption": ref(1, 1, caption), "summary": ref(1, 8, summary), "citation": ref(1, 9, citation),
                   "header_line": 2, "rows": [3, 4, 5, 6]}
        parent_row = {"statement_date": "2026-10-03", "scope": "MINERAL RESOURCE STATEMENT – EXAMPLE", "value": "3.987"}
        cutoff = {"quote": "Mineral Resource Estimate for Example of 19.4 Mt at 500 ppm TREO.",
                  "metadata": {"cutoff": {"amount": "300", "unit": "ppm", "analyte": "TREO"}}}
        grid = "\n".join((caption, row("Classification", "Tonnes (Mt)", "TREO (ppm)"),
                          row("Measured", "5.3", "501"), row("Indicated", "10.1", "500"),
                          row("Inferred", "4.0", "600"), row("Total", "19.4", "523"), "", summary, citation))
        output = _reported_class_subtotal(PDFDocument(SHA, (grid,), "native-layout"), binding, parent_row, cutoff)
        self.assertEqual((output[0], output[2]), ("15.4", ("15.35", "15.45")))
        for pinned, before, after in (("caption", "Example", "Other"), ("caption", "300ppm", "400ppm"),
                                       ("citation", "3 October", "4 October")):
            changed = copy.deepcopy(binding)
            changed[pinned]["quote"] = changed[pinned]["quote"].replace(before, after)
            with self.subTest(after=after):
                self.assertIsNone(_reported_class_subtotal(
                    PDFDocument(SHA, (grid.replace(before, after),), "native-layout"), changed, parent_row, cutoff))
        for before, after in (("Tonnes (Mt)", "Tonnes (kt)"), ("Indicated", "Probable"), ("10.1", "11.1"),
                              ("\n\n" + summary, "\nTable 2: Ore Reserve\n" + summary)):
            with self.subTest(after=after), self.assertRaises(ValueError):
                altered = grid.replace(before, after, 1)
                _reported_class_subtotal(PDFDocument(SHA, (altered,), "native-layout"), binding, parent_row, cutoff)

    def test_share_uses_treo_denominator_and_propagates_reported_precision(self):
        self.assertEqual(verify_printed_group("25.3", ["35", "132", "19", "4"], "751"), ("25.25", "25.35"))
        self.assertEqual(verify_printed_group("192", ["154.7", "37.4"]), ("191.5", "192.5"))
        for number, values, treo in (("25.3", ["35", "132", "19", "4"], "493"),
                                     ("233", ["13.3", "154.7", "34.9", "5.9"], None),
                                     ("25.3", ["35", "132", "19", "4"], "0"),
                                     ("25.3", ["35", "132", "19", "-4"], "751")):
            with self.subTest(number=number, values=values, treo=treo), self.assertRaises(ValueError):
                verify_printed_group(number, values, treo)

    def test_cited_class_mass_checks_scope_day_class_subtotals_and_native_units(self):
        caption = "Table 1: Example Mineral Resource Estimate at 0.20% TREO Cut-off."
        claim = ("An independent Resource for Example of 29.98Mt @ 1.04% TREO over ~4.6km – including a "
                 "Measured and Indicated Resource of 26.3Mt @ 1.04% TREO (ASX 30 Nov 2023).")
        binding = {"citation_subject": "Example", "citation": ref(2, 1, claim), "rows": [4, 5, 6, 7],
                   "panel": {"anchor": ref(1, 1, caption), "anchor_end": 1, "tiers": [2, 3]}}
        grid = "\n".join((caption, row("Classification", "Geology", "Tonnes", "TREO"), row("", "", "(Mt)", "(%)"),
                          row("Measured", "Subtotal", "5.17", "1.34"), row("Indicated", "Subtotal", "21.13", "1.02"),
                          row("Inferred", "Subtotal", "3.68", "0.75"), row("TOTAL", "", "29.98", "1.04")))
        document = PDFDocument(SHA, (grid, claim), "native-layout")
        value, precision, proof = read_cited_class_mass(document, binding, "2023-11-30")
        self.assertEqual((value, precision), ("26.3", ("26.25", "26.35")))
        self.assertNotIn("grade", proof)
        for before, after in (("(Mt)", "(kt)"), ("Indicated", "Probable"), ("21.13", "31.13"),
                              ("29.98", "29.97"), ("Subtotal", "Oxide")):
            with self.subTest(after=after), self.assertRaises(ValueError):
                altered = PDFDocument(SHA, (grid.replace(before, after, 1), claim), "native-layout")
                read_cited_class_mass(altered, binding, "2023-11-30")
        with self.assertRaises(ValueError):
            read_cited_class_mass(document, binding, "2023-11-29")

    def test_contained_treo_binds_the_compound_unit_and_class_subtotals(self):
        caption = "Table 1: Example Mineral Resource Estimate at 0.20% TREO Cut-off."
        panel = {"anchor": ref(1, 1, caption), "anchor_end": 1, "tiers": [2, 3],
                 "unit_labels": {"Contained": "TREO (t)"}}
        grid = "\n".join((caption,
                          row("Classification", "Geology", "Tonnes", "TREO", "Contained", "Contained"),
                          row("", "", "(Mt)", "(%)", "TREO (t)", "Nd2O3+Pr6O11 (t)"),
                          row("Measured", "Subtotal", "5.17", "1.34", "69,300", "19,500"),
                          row("Indicated", "Subtotal", "21.13", "1.02", "215,400", "62,300"),
                          row("Inferred", "Subtotal", "3.68", "0.75", "27,600", "7,300"),
                          row("TOTAL", "", "29.98", "1.04", "312,300", "89,300")))
        document = PDFDocument(SHA, (grid,), "native-layout")
        readings = read_classified_contained_treo(document, panel, [4, 5, 6, 7])
        self.assertEqual(str(sum(readings[category][1][0] for category in ("Measured", "Indicated"))), "284700")
        self.assertEqual(readings["Measured"][0]["Contained"]["unit"]["text"], "TREO (t)")
        for before, after in (("TREO (t)", "TREO (kg)"), ("Indicated", "Probable"), ("Subtotal", "Oxide"),
                              ("215,400", "62,300"), (caption, caption.replace("0.20", "0.40")),
                              ("Indicated", "Table 2: " + "\n" + "Indicated")):
            altered = PDFDocument(SHA, (grid.replace(before, after, 1),), "native-layout")
            with self.subTest(after=after), self.assertRaises(ValueError):
                read_classified_contained_treo(altered, panel, [4, 5, 6, 7])
        with self.assertRaises(ValueError):
            read_classified_contained_treo(document, panel, [4, 4, 6, 7])

    def test_continued_panel_rejects_reserve_boundary_and_other_jorc_rows(self):
        caption = "Summary of Global Mineral Resources continued"
        grid = "\n".join((caption, row("Category", "Dy2O3", "Tb4O7"), row("", "ppm", "ppm"),
                          "", row("Grand Total", "19", "4")))
        pin = {"anchor": ref(1, 1, caption), "anchor_end": 1, "tiers": (2, 3)}
        required = (("Dy2O3", "ppm"), ("Tb4O7", "ppm"))
        doc = PDFDocument(SHA, (grid,), "native-layout")
        self.assertEqual(read_panel_cells(doc, pin, "Grand Total", 5, required)["Dy2O3"]["literal"], "19")
        with self.assertRaises(ValueError):
            read_panel_cells(doc, pin, "Inferred", 5, required)
        for changed in (grid.replace("\n\n", "\nTable 3: Ore Reserve\n"), grid.replace("ppm", "t")):
            with self.assertRaises(ValueError):
                read_panel_cells(PDFDocument(SHA, (changed,), "native-layout"), pin, "Grand Total", 5, required)

    def test_merged_inline_headers_keep_reported_base_case_separate(self):
        caption = "Table 5: Example Inferred Mineral Resource sensitivity"
        printed = "570 (reported) 671 2,058"
        witness = ref(1, 3, printed, entry_locator="PDF page 1, line 3, columns 39-43")
        definition = ref(2, 1, "NdPr = Nd2O3 + Pr6O11")
        binding = {"field": "ndpr", "source_sha256": SHA, "scope": caption, "parent_field": "inf_treo_grade",
                   "relationship": "CLASSIFIED_ROW", "parent": witness, "caption": ref(1, 1, caption),
                   "definition": definition, "lane": {"heading": [2, "NdPr (ppm)"], "unit": "ppm", "row": 3}}
        item = parent(caption, witness)
        item["category"] = "INFERRED_ONLY"
        data = {"inf_treo_grade": [item]}
        text = "\n".join((caption, "                   NdPr (ppm) TREO (ppm)", row("570 (reported)", "671", "2,058")))
        doc = PDFDocument(SHA, (text, definition["quote"]), "native-layout")
        result = _read_group(doc, data, binding)
        self.assertEqual((result[2][0], result[3][0]), ("671", "INFERRED_ONLY"))
        item["evidence"]["quote"] = printed.replace("570", "500")
        self.assertIsNone(_read_group(doc, data, binding))

    def test_cross_page_total_requires_same_named_cutoff_and_printed_values(self):
        before = "Table 4: Summary of Example Resources at 0.20% TREO Cut-off."
        after = before.replace("Table 4", "Table 9")
        total = "TOTAL 29.98 1.04 29 312,300 89,300"
        bound = ref(1, 1, before)
        data = {"mre_scope": [parent(before, bound)]}
        binding = {"field": "ndpr", "source_sha256": SHA, "scope": before, "parent_field": "mre_scope",
                   "relationship": "EQUIVALENT_TOTAL", "parent": bound, "caption": ref(2, 1, after),
                   "parent_total": ref(1, 2, total),
                   "lane": {"heading": [2, "Nd2O3+Pr6O11"], "unit": "kg/t", "unit_line": 3, "row": 4}}
        current = "\n".join((after, row("Class", "Mt", "TREO", "Nd2O3+Pr6O11", "Ratio", "TREO", "NdPr"),
                             row("", "Mt", "%", "(kg/t)", "%", "t", "t"),
                             row("TOTAL", "29.98", "1.04", "2.9", "29", "312,300", "89,300")))
        document = PDFDocument(SHA, (before + "\n" + total, current), "native-layout")
        self.assertEqual(_read_group(document, data, binding)[2][0], "2.9")
        for change, alteration in (("0.20", "0.40"), ("89,300", "81,300")):
            with self.subTest(change=change):
                changed = current.replace(change, alteration)
                altered = copy.deepcopy(binding)
                altered["caption"]["quote"] = after.replace(change, alteration)
                document = PDFDocument(SHA, (before + "\n" + total, changed), "native-layout")
                self.assertIsNone(_read_group(document, data, altered))

    def test_adjacent_summary_requires_both_original_components_and_compatible_precision(self):
        title = "Yttria REE Mineral Resource Estimate in accordance with the JORC (2012) Code"
        witness = ref(1, 1, title)
        definition = ref(1, 7, "• Magnet Rare Earth Oxides (MREO) defined as Pr, Nd, Tb, Dy")
        total = ref(1, 4, "Total 15.0 15 64 24 3.7")
        data = {"mre_scope": [parent(title, witness)]}
        scope = {"field": "hree_dytb", "source_sha256": SHA, "scope": title, "parent_field": "mre_scope",
                 "relationship": "TOTAL_SUMMARY", "parent": witness, "caption": witness, "definition": definition,
                 "parent_total": total, "grade_header": 2, "grade_units": 3, "total_row": 4,
                 "lane": {"heading": [5, "Dy-Tb"], "unit": "ppm", "row": 6}}
        grid = "\n".join((title, row("Category", "Tonnes", "Pr6O11", "Nd2O3", "Dy2O3", "Tb4O7"),
                          row("", "Mt", "ppm", "ppm", "ppm", "ppm"),
                          row("Total", "15.0", "15", "64", "24", "3.7"), row("", "", "Pr-Nd", "Dy-Tb"),
                          row("", "", "79ppm", "27.7ppm"), definition["quote"]))
        document = PDFDocument(SHA, (grid,), "native-layout")
        result = _read_group(document, data, scope)
        self.assertEqual(result[2][0], "27.7")
        self.assertEqual(result[3][0], "TOTAL")
        self.assertEqual(len(result[3][3]["component_grade_witnesses"]), 2)
        for field, replacement in (("27.7ppm", "79ppm"), ("Tb4O7", "Tb2O3"), ("Dy-Tb", "Dy-Tb ratio")):
            with self.subTest(field=field):
                altered = PDFDocument(SHA, (grid.replace(field, replacement),), "native-layout")
                self.assertIsNone(_read_group(altered, data, scope))
