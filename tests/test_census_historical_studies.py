"""Reserve renamed-study display for the verified historical asset and completed notice."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from au_ree_v3.census_display_evidence import replay_study_milestones
from au_ree_v3.census_display_recovery import planned_production_dates
from au_ree_v3.census_forecast_display import (
    annual_product_rows, archived_study_product_rows, archived_study_rate_rows, configured_product_descriptions,
    product_description_rows,
    read_staged_production_table, read_steady_state_product, sold_product_rows, steady_state_product_rows,
)
from au_ree_v3.census_historical_studies import (
    _archived_exchange_notice, _named_release, _renaming, archived_feasibility_facts, cited_study_facts,
    linked_study_release, original_study_locations, reported_study_facts,
)
from au_ree_v3.contracts.temporal import TemporalEvidence
from au_ree_v3.documents import DocumentError, PDFDocument


class HistoricalStudyTests(TestCase):
    def test_dated_display_requires_exact_replayed_study(self):
        day = "2025-02-01"
        proof = dict(sha256="a" * 64, quote="Results", locator="Table", page=1, published_at=day,
                     metadata={"temporal_decision_id": "b" * 64})
        item = dict(value="DFS · " + day, origin="PUBLISHED_MILESTONE", context={"stage": "DFS"},
                    statement_date=day, date_basis="RESULTS_RELEASE_DATE", scope="A", evidence=proof)
        project = {"project_id": "p", "cells": {"latest_study": {"entries": [item]}}}
        fact = ("p", "DFS", day, "RESULTS_RELEASE_DATE", "A", proof)

        def replay(*facts):
            with patch("au_ree_v3.census_display_evidence.study_facts", return_value=facts):
                return list(replay_study_milestones(
                    project, {"census_historical_study_releases_v1": {}}, {}, {}, None,
                    {"cutoff": "2026-12-13", "timezone": "Asia/Taipei"}))

        self.assertEqual(replay(fact)[0][0], item)
        self.assertFalse(replay())
        for pos, change in enumerate(("another", "PFS", "2024-02-01", "PUBLICATION_UPPER_BOUND",
                                      "B", dict(proof, sha256="c" * 64))):
            self.assertFalse(replay((*fact[:pos], change, *fact[pos + 1:])))
        for edit in ({"metadata": {}}, {"page": 5}, {"quote": "unrelated"}, {"published_at": "2027-01-01"}):
            self.assertFalse(replay((*fact[:-1], {**proof, **edit})))

    def test_archived_products_require_selected_milestone_and_exact_receipt(self):
        sha, intake = "a" * 64, "b" * 64
        url, scope = "https://example.org/study.pdf", "Example Rare Earths Feasibility Study"
        planned = "produce intermediate Rare Earths products and an iron oxide based co-product"
        heading = f"Completion of the {scope}"
        rate = "Average annual production of 30,000 tonnes of copper and 72,000 ounces of gold anticipated over a 13 year production period (recovered metal)."
        document = PDFDocument(sha, (f"{heading}\n{planned}\n{rate}",), "fixture")
        pin = {
            "source_sha256": sha, "intake_sha256": intake, "url": url,
            "scope": scope, "stage": "Feasibility Study", "statement_date": "2005-03-30",
            "scope_anchor": {"page": 1, "quote": heading},
            "product_report": {"page": 1, "quote": planned},
            "annual_rate": {"page": 1, "quote": rate},
        }
        evidence = {
            "sha256": sha, "url": url, "published_at": "2005-03-31",
            "metadata": {"report_intake_sha256": intake, "temporal_decision_id": "decision"},
        }
        study = {"origin": "PUBLISHED_MILESTONE", "scope": scope, "statement_date": "2005-03-30",
                 "date_basis": "RESULTS_RELEASE_DATE", "context": {"stage": "Feasibility Study"}, "evidence": evidence}
        survey = SimpleNamespace(cas=SimpleNamespace(read=lambda _: b"pdf"), cache=SimpleNamespace(pdf=lambda *_: document))

        def replay(studies, cutoff="2026-12-01", captured=sha, bindings=pin, reader=archived_study_product_rows):
            with (
                patch("au_ree_v3.census_forecast_display.public_intake_rows", return_value=[]),
                patch("au_ree_v3.census_forecast_display.exact_public_response", return_value={"sha256": captured}),
            ):
                return list(reader(bindings, survey, cutoff, studies))

        rows = replay([study])
        self.assertEqual([row[:3] for row in rows],
                         [("product", "intermediate Rare Earths products", "FORECAST"),
                          ("product", "iron oxide based co-product", "FORECAST")])
        self.assertNotEqual(rows[0][3]["locator"], rows[1][3]["locator"])
        self.assertEqual(rows[0][3]["published_at"], "2005-03-31")
        self.assertEqual(rows[0][4]["statement_date"], "2005-03-30")
        self.assertEqual(replay([study], cutoff="2005-03-30"), [])
        self.assertEqual(replay([study], captured="c" * 64), [])
        self.assertEqual(replay([study], bindings={**pin, "intake_sha256": "c" * 64}), [])
        self.assertEqual(replay([{**study, "scope": "Other project"}]), [])
        self.assertEqual(replay([study, study]), [])
        rates = replay([study], reader=archived_study_rate_rows)
        self.assertEqual([(row[0], row[1], row[4]["unit"], row[4]["context"]["product_basis"]) for row in rates], [
            ("forecast_annual_output", "30,000", "t/yr", "copper (recovered metal)"),
            ("forecast_annual_output", "72,000", "oz/yr", "gold (recovered metal)"),
        ])
        self.assertTrue(all(row[4]["context"]["period"] == "Average annual production over 13 years" for row in rates))
        self.assertNotEqual(rates[0][3]["locator"], rates[1][3]["locator"])
        self.assertEqual(replay([study], captured="c" * 64, reader=archived_study_rate_rows), [])
        self.assertEqual(replay([study], cutoff="2005-03-30", reader=archived_study_rate_rows), [])

    def test_archived_staged_rates_need_matching_period_and_native_values(self):
        from au_ree_v3.census_forecast_display import _reported_annual_rates

        rate = "Project EBITDA is forecast at A$21.5 million and A$34.9 million for production at 10,500 tonnes per annum (tpa) and 15,000 tpa of Rare Earths oxides equivalents respectively"
        period = ("Project EBITDA is forecast at A$21.5 million in year two of operation when forecast production is "
                  "equivalent to 10,500 tonnes of Rare Earths oxide (REO), increasing to A$34.9 million in year five "
                  "as expected project volumes increase to 15,000 tonnes of REO.")
        self.assertEqual([(row[0], row[2], row[4]) for row in _reported_annual_rates(rate, period)], [
            ("10,500", "t/yr", "year two of operation"), ("15,000", "t/yr", "year five of operation"),
        ])
        self.assertEqual(list(_reported_annual_rates(rate, "")), [])
        self.assertEqual(list(_reported_annual_rates(rate, period.replace("15,000", "16,000"))), [])

    def test_steady_state_forecast_distinguishes_annual_output_lifetime_mass_and_design_rate(self):
        sha, capture = "a" * 64, "b" * 64
        day, scope = "2026-11-18", "Example Niobium Project"
        caption = "Table 1: Production outcomes"
        product = "Product Ferroniobium (FeNb)"
        crosscheck = "Steady-state / LOM FeNb Production 20,000 tpa / 334 kt"
        table = {
            "table": {"page": 1, "locator": "PDF page 1, line 1", "quote": caption},
            "table_line": 1, "header": 2, "row": 3,
            "crosscheck": {"page": 2, "locator": "PDF page 2, line 1", "quote": crosscheck}, "crosscheck_line": 1,
            "product": {"page": 2, "locator": "PDF page 2, line 2", "quote": product}, "product_line": 2,
        }
        report = "\n".join((caption, f"{'Key Project Metrics':48}{'Unit':16}Outcome",
                            f"{'Ferroniobium Steady-State Production Rate':48}{'tpa FeNb':16}20,000"))
        summary = f"{'Steady-state / LOM FeNb Production':48}20,000 tpa / 334 kt\n{'Product':48}Ferroniobium (FeNb)"
        design = "Ferroniobium Alloy Production Rate  dtpa  20,212"
        document = PDFDocument(sha, (report, summary, design), "fixture")
        pin = {"scope": scope, "stage": "PFS", "statement_date": day, "steady_state_production": table,
               "project_id": "project", "source_sha256": sha, "receipt_sha256": capture}
        edition = {"sha256": sha, "final_url": "https://example.org/study.pdf", "receipt_sha256": capture,
                   "acquired_at": "2026-11-19T00:00:00Z", "reacquired_at": None}
        milestone = {"origin": "PUBLISHED_MILESTONE", "scope": scope, "statement_date": day,
                     "context": {"stage": "PFS"}, "date_basis": "RESULTS_RELEASE_DATE",
                     "evidence": {"sha256": sha, "published_at": day, "metadata": {"source_capture_sha256": capture}}}
        proof = TemporalEvidence(sha, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-19", edition["final_url"], capture)

        def replay(studies, cutoff="2026-12-01"):
            with patch("au_ree_v3.census_forecast_display._bound_forecast_document", return_value=(edition, document, (proof,))):
                return list(steady_state_product_rows(pin, {}, None, None, None, cutoff, studies))

        (pfield, native_product, _, _p_evidence, _), (rfield, rate, origin, evidence, fields) = replay([milestone])
        self.assertEqual((pfield, native_product), ("product", "Ferroniobium (FeNb)"))
        self.assertEqual((rfield, rate, origin, fields["unit"]), ("forecast_annual_output", "20,000", "FORECAST", "t/yr"))
        self.assertEqual(evidence["metadata"]["period_crosscheck"]["quote"], crosscheck)
        self.assertEqual(fields["raw_unit"], "tpa FeNb")
        for before in (report.replace("20,000", "20,212"), report.replace("tpa FeNb", "kt FeNb "),
                       report.replace("Steady-State Production Rate", "Alloy Design Capacity      ")):
            with self.subTest(before=before), self.assertRaises(ValueError):
                read_steady_state_product(PDFDocument(sha, (before, summary, design), "fixture"), table)
        self.assertEqual(replay([milestone], cutoff="2026-11-17"), [])
        self.assertEqual(replay([{**milestone, "scope": "Another Project"}]), [])
        self.assertEqual(replay([{**milestone, "evidence": {**milestone["evidence"], "metadata": {"source_capture_sha256": "c" * 64}}}]), [])
        second_capture = {**edition, "receipt_sha256": "c" * 64}
        project = SimpleNamespace(project_id=pin["project_id"])
        with patch("au_ree_v3.census_forecast_display.steady_state_product_rows", return_value=iter(())) as reader:
            list(configured_product_descriptions((pin,), (edition, second_capture), project, None, None, "2026-12-01",
                                                 [milestone], pending={"forecast_annual_output"}))
            self.assertEqual(reader.call_args.args[1], {sha: edition})
            reader.reset_mock()
            list(configured_product_descriptions((pin,), (second_capture,), project, None, None, "2026-12-01",
                                                 [milestone], pending={"forecast_annual_output"}))
            reader.assert_not_called()

    def test_native_concentrate_description_needs_co_located_completed_study(self):
        source = "a" * 64
        name = "Quartz Mineral Sands Project"
        quote = "The Quartz Project will use gravity separation to produce a heavy mineral concentrate."
        pin = {"subject": "Quartz", "page": 3, "description": {"quote": quote}}
        study = {"origin": "PUBLISHED_MILESTONE", "scope": name, "statement_date": "2024",
                 "date_basis": "RESULTS_RELEASE_DATE", "evidence": {"sha256": source, "page": 3,
                     "quote": "The Quartz DFS was completed in 2024.", "published_at": ""}}
        edition = {"sha256": source, "final_url": "https://example.org/study.pdf", "receipt_sha256": "b" * 64,
                   "acquired_at": "2025-01-01T00:00:00Z", "reacquired_at": None}
        document = PDFDocument(source, ("", "", quote), "fixture")
        proof = TemporalEvidence(source, "ARCHIVED_PUBLIC_CAPTURE", "2025-01-01", edition["final_url"], "b" * 64)
        project = SimpleNamespace(name=name)
        survey = SimpleNamespace(cas=SimpleNamespace(read=lambda _: b"source PDF"))

        def replay(studies, *, text=quote, cutoff="2026-12-01"):
            with (patch("au_ree_v3.census_forecast_display._bound_forecast_document", return_value=(edition, document, (proof,))),
                  patch("au_ree_v3.census_forecast_display.open_table_geometry", return_value=nullcontext()),
                  patch("au_ree_v3.census_forecast_display.study_region",
                        return_value={"quote": text, "locator": "PDF page 3, bounding box fixture"})):
                return list(product_description_rows(pin, {}, project, survey, None, cutoff, studies))

        [(field, value, origin, evidence, context)] = replay([study])
        self.assertEqual((field, value, origin), ("product", "heavy mineral concentrate", "FORECAST"))
        self.assertEqual(evidence["metadata"]["public_by"], "2025-01-01")
        self.assertEqual(context["statement_date"], "2024")
        self.assertEqual(replay([{**study, "scope": "Different Project"}]), [])
        self.assertEqual(replay([{**study, "evidence": {**study["evidence"], "page": 4}}]), [])
        self.assertEqual(replay([study], text=quote.replace("Quartz", "Other")), [])
        self.assertEqual(replay([study], cutoff="2024-12-31"), [])
        self.assertEqual(replay([study, study]), [])

    def test_average_annual_production_uses_the_scope_and_production_lane(self):
        sha = "a" * 64
        subject = "Quartz products will be sold as concentrates."
        caption = "Quartz indicative shipping schedule"
        panel = (
            subject,
            " " * 26 + "Average Annual  Size of",
            "Product",
            " " * 27 + "Production (t)  Shipment (t)",
            f"{'Zircon':32}1,234           222",
            f"{'Zircon Concentrate':32}2,345           111",
            caption,
        )
        table = {
            "page": 1, "asset": "Quartz", "subject_line": 1, "header_lines": [2, 3, 4], "body_lines": [5, 6],
            "subject": {"page": 1, "quote": subject, "locator": "PDF page 1, line 1"},
            "caption": {"page": 1, "quote": caption, "locator": "PDF page 1, line 7"},
        }
        study = {"sha256": sha, "published_at": "2020-06-10", "metadata": {"temporal_decision_id": "decision"}}

        def replay(lines=panel, fingerprint=sha, scope="Quartz Sands Project"):
            document = PDFDocument(fingerprint, ("\n".join(lines),), "fixture")
            return list(annual_product_rows(document, study, scope, "2020-06-04", table))

        rows = replay()
        self.assertEqual([(f, v, fields["unit"], fields["context"]["product_basis"])
                          for f, v, _, _, fields in rows if f == "forecast_annual_output"],
                         [("forecast_annual_output", "1,234", "t/yr", "Zircon"),
                          ("forecast_annual_output", "2,345", "t/yr", "Zircon Concentrate")])
        proof = rows[1][3]
        self.assertEqual(proof["published_at"], "2020-06-10")
        self.assertEqual(rows[1][4]["statement_date"], "2020-06-04")
        self.assertEqual(proof["metadata"]["rate_value"]["text"], "1,234")
        for invalid in (
            {1: panel[1].replace("Average Annual", "Life of Mine  ")},
            {1: " " * 43 + "Average Annual"},
            {5: panel[5].replace("Zircon Concentrate", "Zircon            ")},
            {5: panel[5].replace("2,345", "     ")},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                replay(tuple(invalid.get(i, v) for i, v in enumerate(panel)))
        with self.assertRaises(ValueError):
            replay(fingerprint="b" * 64)
        with self.assertRaises(ValueError):
            replay(scope="Another Sands Project")

    def test_staged_annual_rates_require_a_product_and_duration_under_each_stage(self):
        caption = "Table 8: Project financial metrics – nominal case"
        panel = (
            caption,
            f"{'Production physicals':38}Stage 1         Stage 2a",
            f"{'Product type':38}DSO             Phos-RE Con",
            f"{'Av. prod. rate (dry) (ktpa)':38}270             670",
            f"{'Duration (yr)':38}3.0             2.0",
        )
        table = {"page": 1, "header_line": 2, "row_lines": [3, 4, 5],
                 "caption": {"page": 1, "quote": caption, "locator": "PDF page 1, line 1"}}

        def replay(lines):
            doc = PDFDocument("a" * 64, ("\n".join(lines),), "fixture")
            return read_staged_production_table(doc, table)

        raw_unit, proof, rows = replay(panel)
        self.assertEqual(raw_unit, "ktpa")
        self.assertEqual(proof["table_caption"]["quote"], caption)
        self.assertEqual([[span.text for span in row] for row in rows],
                         [["Stage 1", "DSO", "270", "3.0"], ["Stage 2a", "Phos-RE Con", "670", "2.0"]])
        for index, replacement in (
            (1, panel[1].replace("Stage 2a", "Stage 1")),
            (3, panel[3].replace("Av. prod. rate (dry)", "Ore mining rate (dry)")),
            (3, panel[3][:-3] + " " * 12 + "670"),
            (4, panel[4].replace("2.0", "0.0")),
            (4, "Table 9: Another scenario"),
        ):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                replay(panel[:index] + (replacement,) + panel[index + 1:])

    def test_native_locations_keep_study_mentions_separate_from_verified_results(self):
        document = PDFDocument("a" * 64, (
            "The issuer released the Scoping Study for Quartz Sands.\nNPV and IRR are presented below.",
            "The issuer plans to release the DFS for Quartz Sands.\nA later study will follow.\n",
            "The annual report refers to results from several feasibility studies.",
            "Prospect inventory without project development studies.",
        ), "fixture")
        locations = list(original_study_locations(document))
        self.assertEqual([(row["page"], row["line"], row["recognized_stage_roles"]) for row in locations],
                         [(1, 1, ["Scoping"]), (2, 1, []), (3, 1, [])])
        self.assertEqual(locations[0]["quote"], "The issuer released the Scoping Study for Quartz Sands.")
        self.assertIn("NPV and IRR", locations[0]["context"])

    def test_archived_feasibility_keeps_issuer_label_and_requires_completed_scoped_results(self):
        sha = "a" * 64
        notice = {
            "title": "Completion of the Quartz Ridge Rare Earths Feasibility Study", "date": "30 March 2005",
            "source_sha256": sha, "intake_sha256": "b" * 64,
            "release": "Quartz (ASX code QSP, “Quartz”) is pleased to announce the completion of the Quartz Ridge Rare Earths Feasibility Study.",
            "mine_scope": "The study proposes to mine ore at Quartz Ridge in Western Australia.",
            "outcome": "The NPV is forecast at A$106 million and the projected IRR is 30%.",
        }
        case = {"project_id": "pid", "asset": "Quartz Ridge", "notice": notice}
        result_url = "https://wcsecure.weblink.com.au/pdf/QSP/00509633.pdf"
        proof = TemporalEvidence(sha, "PUBLISHER_EDITION_RECORD", "2005-03-30", result_url, "c" * 64)

        def replay(changes=None, name="Quartz Ridge Project", cutoff="2026-12-01"):
            variant = {**notice, **(changes or {})}
            document = PDFDocument(sha, ("\n".join(variant[k] for k in ("title", "date", "release", "mine_scope", "outcome")),), "fixture")
            study = {**case, "notice": variant}
            profile = {"schema": "census-archived-feasibility-results-v1", "records": [study]}
            registry = {"pid": SimpleNamespace(name=name, listing_code="QSP")}
            survey = SimpleNamespace(cas=SimpleNamespace(read=lambda _: b"fixture"), cache=SimpleNamespace(pdf=lambda *_: document))
            with patch("au_ree_v3.census_historical_studies._archived_exchange_notice",
                       return_value=(result_url, {"at": "2026-12-04T00:00:00Z"}, proof)):
                return list(archived_feasibility_facts(profile, registry, survey, cutoff))

        row, = replay()
        self.assertEqual(row[1:5], ("Feasibility Study", "2005-03-30", "PUBLICATION_UPPER_BOUND", "Quartz Ridge Rare Earths Feasibility Study"))
        self.assertEqual(row[5]["metadata"]["publisher_archive_sha256"], "c" * 64)
        self.assertEqual(replay({"release": notice["release"].replace("announce the completion", "plan the completion")}), [])
        self.assertEqual(replay({"outcome": "The financial results will follow next year."}), [])
        self.assertEqual(replay({"mine_scope": "The study proposes to mine ore at Another Asset."}), [])
        self.assertEqual(replay(name="Quartz Ridge Project — East resource scope"), [])
        self.assertEqual(replay(cutoff="2005-03-29"), [])

    def test_archived_exchange_notice_binds_identifier_title_date_and_public_pdf(self):
        sha, archive = "a" * 64, "b" * 64
        title, day = "Completion of the Quartz Ridge Rare Earths Feasibility Study", "2005-03-30"
        pin = {"exchange_document_id": "00509633", "source_sha256": sha, "intake_sha256": "c" * 64}
        response = {"sha256": sha, "at": "2026-12-04T00:00:00Z"}
        row = {"document_id": "00509633", "headline": title, "archive_day": day}
        store = SimpleNamespace(read=lambda _: b"index bytes")
        with (patch("au_ree_v3.census_historical_studies.public_intake_rows", return_value=[]),
              patch("au_ree_v3.census_historical_studies.exact_public_response",
                    side_effect=lambda *args: response if args[-1] == "application/pdf" else {"sha256": archive}),
              patch("au_ree_v3.census_historical_studies.parse_archive_index", return_value=[row]) as index):
            url, _, proof = _archived_exchange_notice(pin, "QSP", title, day, store)
            self.assertEqual(url, "https://wcsecure.weblink.com.au/pdf/QSP/00509633.pdf")
            self.assertEqual(proof.reference_sha256, archive)
            for changed in ({"archive_day": "2005-03-31"}, {"headline": "Other project's results"}, {"document_id": "00509634"}):
                index.return_value = [{**row, **changed}]
                with self.assertRaises(ValueError):
                    _archived_exchange_notice(pin, "QSP", title, day, store)

    def test_scoped_study_table_exposes_only_sold_product_labels(self):
        sha = "a" * 64
        heading = "Table 7: Key Physicals Measure Unit Ore Reserve Physicals1"
        end = "Pricing assumptions"
        panel = "\n".join((heading, "Product Sold – Terbium oxide kt 0.4",
                            "Rare Earth Concentrate – Internally processed kt 280",
                            "Product Sold – Zircon kt 3", end, "Product Sold – Yttrium oxide kt 2"))
        pdf = PDFDocument(sha, ("Cover", panel), "fixture")
        evidence = {"sha256": sha, "metadata": {"study_outcome": {"page": 2}}}
        table = {"page": 2, "heading": heading, "end": end}
        row, = sold_product_rows(pdf, evidence, "Quartz deposit", "2026-11-01", table)
        self.assertEqual(row[:3], ("product", "Terbium oxide", "FORECAST"))
        self.assertNotIn("unit", row[4])
        self.assertIn("0.4", row[3]["quote"])
        self.assertEqual(list(sold_product_rows(pdf, evidence, "Quartz deposit", "2026-11-01", {**table, "page": 1})), [])

    def test_issuer_results_keep_the_previous_results_day_and_require_exact_scope(self):
        sha = "a" * 64
        project = SimpleNamespace(project_id="pid", name="Quartz Sands Project", listing_code="QSP",
                                  developer="Quartz Resources Limited")
        cover = "Quartz Resources Limited (ASX: QSP)"
        outcome = "The DFS shows strong results for Quartz Sands Project, with positive NPV and IRR."
        past = "Quartz released an updated DFS for the Quartz Sands Project on 04 June 2020."
        plan = "Quartz plans to release an updated DFS for the Quartz Sands Project on 04 June 2020."
        wrong_scope = "Quartz released an updated DFS for the Other Project on 04 June 2020."
        future = "Quartz released an updated DFS for the Quartz Sands Project on 11 June 2020."
        identified = {"issuer_cover": cover, "source_sha256": sha, "url": "https://example.org/results.pdf",
                      "intake_sha256": "receipt", "result": {"page": 2, "quote": outcome}}
        registry = {"pid": project}
        decision = SimpleNamespace(status="ELIGIBLE", publication_date="2020-06-10", decision_id="time")

        def replay(quote, header=cover, site=project):
            case = {"project_id": "pid", "stage": "DFS", "report": {
                **identified, "issuer_cover": header, "release": {"page": 2, "quote": quote},
            }}
            pdf = PDFDocument(sha, (header, f"{quote}\n{outcome}"), "fixture")
            survey = SimpleNamespace(cas=SimpleNamespace(read=lambda _: b"fixture"),
                                     cache=SimpleNamespace(pdf=lambda *_: pdf))
            with patch("au_ree_v3.census_historical_studies._official_capture", return_value=decision):
                return list(reported_study_facts([case], {**registry, "pid": site}, survey, "Asia/Taipei", "2026-12-01"))

        row, = replay(past)
        self.assertEqual(row[1:5], ("DFS", "2020-06-04", "RESULTS_RELEASE_DATE", project.name))
        self.assertEqual(row[5]["published_at"], "2020-06-10")
        for quote in (plan, wrong_scope, future):
            with self.subTest(quote=quote):
                self.assertEqual(replay(quote), [])
        self.assertEqual(replay(past, "Quartz Resources Limited (ASX: NQZ)"), [])
        narrow = SimpleNamespace(**{**vars(project), "name": "Quartz Sands Project — Quartz DEPOSIT7"})
        self.assertEqual(replay(past, site=narrow), [])

    def test_attached_dfs_preserves_stage_scope_and_requires_exact_capture(self):
        sha, cutoff = "a" * 64, "2026-12-01"
        project = SimpleNamespace(project_id="pid", name="Quartz Sands Project", listing_code="QSP")
        release = ("Quartz Sands Ltd (ASX: QSP) is pleased to provide an updated Definitive Feasibility Study (DFS) "
                   "for Stage 1 of the Quartz Sands Project.")
        attachment = "The Executive Summary of the DFS is attached to this announcement."
        pin = {"project_id": "pid", "source_sha256": sha, "stage": "DFS", "published_scope": True,
               "release_page": 2, "release_quote": release, "scope_page": 2, "scope_quote": attachment,
               "publication_page": 1, "publication_quote": "13 July 2026"}
        decision = {"status": "ELIGIBLE", "source_sha256": sha, "cutoff": cutoff,
                    "publication_date": "2026-07-13", "decision_id": "decision"}
        filed = {"sha256": sha, "project_ids": ["pid"], "receipt_sha256": "capture",
                 "display_dated_capture_sha256": "capture", "display_announcement_temporal_decision": decision}
        pdf = PDFDocument(sha, ("13 July 2026", "\n".join((release, attachment))), "fixture")
        temporal = SimpleNamespace(status="ELIGIBLE", cutoff=cutoff)
        profile = {"schema": "census-linked-study-sections-v1", "records": [pin]}
        stage, date, scope, proof = linked_study_release(project, filed, pdf, temporal, profile)
        self.assertEqual((stage, date, scope), ("DFS", "2026-07-13", "Quartz Sands Project · Stage 1"))
        self.assertEqual(proof["study_date_basis"], "RESULTS_RELEASE_DATE")
        self.assertIsNone(linked_study_release(project, {**filed, "project_ids": ["pid", "other"]}, pdf, temporal, profile))
        self.assertIsNone(linked_study_release(project, {**filed, "display_dated_capture_sha256": "other"}, pdf, temporal, profile))

    def test_cited_bankable_study_uses_exchange_release_day_and_original_stage(self):
        module = "au_ree_v3.census_historical_studies"
        sha, cutoff = "a" * 64, "2026-12-01"
        cover = PDFDocument(sha, ("EXAMPLE NL ABN 01 234 567 890 ASX: EXM", "Report"), "fixture")
        pin = {"source_sha256": sha, "physical_page": 2, "issuer_abn": "ABN 01 234 567 890",
               "url": "https://example.org/report.pdf", "intake_sha256": "report",
               "citation": "statement-region", "result": "result-region"}
        case = {"project_id": "example", "report": pin, "archive_intake_sha256": "archive"}
        registry = {"example": SimpleNamespace(name="Quartz Sands Project", listing_code="EXM", developer="Example NL")}
        survey = SimpleNamespace(cas=SimpleNamespace(read=lambda _: b"exact fixture"), cache=SimpleNamespace(pdf=lambda *_: cover))
        citation = {"quote": "Financial outcomes of the Quartz Project’s Optimised Bankable Feasibility Study are as below "
                            "– as reported to the ASX on 1 October 2014.", "page": 2, "locator": "PDF page 2"}
        result = {"quote": "Internal rate of return 26.5%"}
        index = {"document_id": "12345678", "archive_day": "2014-10-01", "headline": "Completion of Quartz Optimisation Study"}
        verified = SimpleNamespace(status="ELIGIBLE", publication_date="2015-07-31", decision_id="decision")

        with (patch(module + "._official_capture", return_value=verified),
              patch(module + ".open_table_geometry", return_value=nullcontext()),
              patch(module + ".study_region", side_effect=lambda _, page, name: citation if name == "statement-region" else result),
              patch(module + ".public_intake_rows", return_value=()),
              patch(module + ".exact_public_response", return_value={"sha256": "index"}),
              patch(module + ".parse_archive_index", return_value=[index]) as archive):
            item, = cited_study_facts([case], registry, survey, None, cutoff)
            self.assertEqual(item[:5], ("example", "BFS", "2014-10-01", "RESULTS_RELEASE_DATE", "Quartz"))
            self.assertEqual(item[5]["published_at"], "2015-07-31")
            archive.return_value = [{**index, "archive_day": "2014-10-02"}]
            self.assertEqual(list(cited_study_facts([case], registry, survey, None, cutoff)), [])

    def test_filed_production_target_preserves_the_original_ligature_and_year(self):
        digest = "a" * 64
        annual = {"evidence": {"sha256": digest}, "scope": "Example DFS", "statement_date": "2025-02-01"}
        edition = {"receipt_sha256": "capture", "sha256": digest, "project_ids": ["example"],
                   "final_url": "https://example.org/study.pdf"}
        temporal = SimpleNamespace(status="ELIGIBLE", decision_id="decision")
        quote = "with ﬁrst production targeted from 2028 to meet a forecast shortfall."
        survey = SimpleNamespace(pages=lambda _: (quote,))
        (token, _, _, proof), = planned_production_dates([annual], {digest: edition}, survey, {"capture": temporal})
        self.assertEqual(token, "2028")
        self.assertEqual(proof["metadata"]["trigger"], "ﬁrst production targeted from 2028")

    def test_filed_release_needs_an_exclusive_same_edition_subarea_witness(self):
        digest = "a" * 64
        project = SimpleNamespace(project_id="pid", name="Example Project — Target scope")
        release = "Example Limited is pleased to announce the outcomes of a Definitive Feasibility Study for the Example Project."
        scope = ("The Definitive Feasibility Study referred to in this announcement has been undertaken to determine "
                 "the viability of the Example Project based solely on the development of the Target deposit.")
        cutoff = "2026-12-01"
        decision = {"status": "ELIGIBLE", "source_sha256": digest, "cutoff": cutoff,
                    "publication_date": "2025-09-15", "decision_id": "decision"}
        edition = {"sha256": digest, "receipt_sha256": "capture", "display_dated_capture_sha256": "capture",
                   "display_announcement_temporal_decision": decision}
        temporal = SimpleNamespace(status="ELIGIBLE", cutoff=cutoff)
        pin = {"project_id": "pid", "source_sha256": digest, "stage": "DFS", "release_page": 1, "release_quote": release,
               "scope_page": 2, "scope_quote": scope}

        def run(binding, active_edition=edition):
            doc = PDFDocument(digest, (release, binding), "fixture")
            profile = {"schema": "census-linked-study-sections-v1", "records": [{**pin, "scope_quote": binding}]}
            return linked_study_release(project, active_edition, doc, temporal, profile)

        stage, day, area, evidence = run(scope)
        self.assertEqual((stage, day, area), ("DFS", "2025-09-15", "Target"))
        self.assertEqual(evidence["study_scope_witness"]["page"], 2)
        self.assertIsNone(run(scope.replace("Target deposit.", "Target deposit and Another deposit.")))
        self.assertIsNone(run(scope.replace("solely ", "")))
        self.assertIsNone(run(scope.replace("Target deposit", "Other deposit")))
        self.assertIsNone(run(scope, {**edition, "display_dated_capture_sha256": "other capture"}))

    def test_study_claim_and_title_identify_the_same_completed_legacy_scope(self):
        scope = "Example Heavy Rare Earths Project"
        heading = f"SCOPING STUDY CONFIRMS DEVELOPMENT OPTIONS FOR {scope}"
        claim = (f"Example Limited is pleased to announce that the Scoping Study undertaken by Technical Associates "
                 f"confirms the business case for development of the {scope}.")
        self.assertTrue(_named_release("Scoping", scope, heading, claim))
        self.assertFalse(_named_release("PFS", scope, heading, claim))
        self.assertFalse(_named_release("Scoping", scope, heading.replace("Example", "Other"), claim))
        self.assertFalse(_named_release("Scoping", scope, heading, claim.replace("confirms", "would confirm")))
        self.assertFalse(_named_release("Scoping", scope, heading, claim.replace("undertaken", "to be undertaken")))

    def test_alias_witness_must_explicitly_name_the_registered_asset(self):
        sha = "a" * 64
        project = SimpleNamespace(project_id="fixed-project", name="Quartz Project")
        edition = {"sha256": sha, "source_key": "renaming", "project_ids": [project.project_id]}
        quote = "Quartz (formerly Example) deposit"
        witness = {"source_sha256":sha,"project_id":project.project_id,"physical_page":1,
                   "name":"Example","original_project_name":"Quartz","role":"FORMER_PROJECT_NAME","quote":quote}
        document = PDFDocument(sha, (quote,), "fixture")
        self.assertEqual(_renaming(project, document, edition, {"scope_witness":witness}).quote, quote)
        other = "Quartz West (formerly Example) deposit"
        with self.assertRaisesRegex(ValueError, "Renaming does not identify"):
            _renaming(project, document, edition, {"scope_witness":{**witness,"original_project_name":"Quartz West","quote":other}})
        with self.assertRaises(DocumentError):
            _renaming(project, PDFDocument(sha, ("Names are still unconfirmed.",), "fixture"), edition,
                      {"scope_witness":witness})
