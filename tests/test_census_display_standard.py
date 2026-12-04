import copy
from pathlib import Path
from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_standard import (
    RESOURCE, add_formal, add_registered_identifiers, audit_formal_values, cell, coverage, entry,
    link_legacy_forecasts, migrate_legacy, read_contract, validate, validate_website_routes,
)


from au_ree_v3.census_resource_window import audit_mre_window, resource_window_mentions
from au_ree_v3.documents import PDFDocument


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/research_profiles"
SHA = "b" * 64
PROJECT = "AU-00000000000000000000"


class CensusDisplayStandardTests(unittest.TestCase):
    def setUp(self):
        self.spec, self.routes = read_contract(CONFIG)

    def test_all_51_routes_and_exact_group_sizes(self):
        self.assertEqual([c["id"] for c in self.spec["columns"][:2]], ["project_name", "developer"])
        self.assertEqual(len(self.spec["columns"]), 45)
        self.assertEqual(sum(c["expanded"] for c in self.spec["columns"]), 15)
        self.assertEqual(len(self.routes), 51)
        self.assertEqual(self.routes[6]["disposition"], "RETIRED")
        self.assertEqual(self.routes[27]["disposition"], "SOURCE")

    def test_verified_count_and_exact_values_including_mre_details(self):
        items = [entry(str(i), "FORMAL_SELECTION", badges=["VERIFIED"], formal_key=[PROJECT, str(i)],
                       lineage_id=str(i)) for i in range(91)]
        project = {"project_id": PROJECT, "cells": {c["id"]: cell() for c in self.spec["columns"]},
                   "review": items[:30], "mre_details": items[30:]}
        reference = {(PROJECT, str(i)): (str(i), str(i)) for i in range(91)}
        doc = {"schema_version": self.spec["schema_version"], "columns": self.spec["columns"],
               "projects": [project]}
        audit = validate(doc, self.spec, reference, {"EVIDENCE_UNBOUND"})
        self.assertEqual(len(audit), 91)
        self.assertEqual({r["category"] for r in audit}, {"REVIEW"})
        self.assertEqual({r["surface"] for r in audit}, {"MRE_DETAILS", "LEGACY_REVIEW"})
        outcomes = {
            "value": lambda x: x["review"][0].update(value="bad"),
            "lineage": lambda x: x["review"][0].update(lineage_id="bad"),
            "extra": lambda x: x["review"].append(x["review"][0]),
            "missing": lambda x: x["review"].pop(),
            "badge": lambda x: x["review"][0]["badges"].append("MADE_UP"),
            "column": lambda x: x["cells"].pop("state"),
            "status": lambda x: x["cells"]["state"].update(status="UNKNOWN"),
        }
        for label, mutate in outcomes.items():
            with self.subTest(label):
                changed = copy.deepcopy(doc)
                mutate(changed["projects"][0])
                with self.assertRaises(ValueError):
                    validate(changed, self.spec, reference, {"EVIDENCE_UNBOUND"})

    def test_formal_audit_distinguishes_expansion_stacks_and_missing_values(self):
        def formal(key):
            return entry(key, "FORMAL_SELECTION", badges=["VERIFIED"], formal_key=[PROJECT, key], lineage_id=key)

        reference = {(PROJECT, key): (key, key) for key in "abcdefg"}
        levels = {"mi_ore_mt": "CORE", "el_la2o3": "EXPANDED_E", "el_nd2o3": "EXPANDED_E"}
        project = {
            "project_id": PROJECT,
            "cells": {"mi_ore_mt": cell([formal("a")]), "el_la2o3": cell([formal("b")]),
                      "el_nd2o3": cell([formal("c"), formal("d")])},
            "mre_details": [formal("e")],
            "review": [formal("f")],
        }
        rows = audit_formal_values([project], levels, reference)
        self.assertEqual([row["category"] for row in rows], [
            "CORE", "EXPANDED_E", "MERGED_IN_CELL", "MERGED_IN_CELL", "REVIEW", "REVIEW", "NOT_FOUND",
        ])
        self.assertEqual({r["entry_ordinal"] for r in rows[2:4]}, {1, 2})
        self.assertEqual({r["verified_entries_in_cell"] for r in rows[2:4]}, {2})
        self.assertEqual([r["surface"] for r in rows[4:6]], ["MRE_DETAILS", "LEGACY_REVIEW"])
        self.assertEqual(rows[-1]["result"], "NOT_FOUND")

    def test_total_only_does_not_become_a_classified_cell(self):
        project = {"entries": {"mi_ore_mt": []}, "mre_details": [], "review": []}
        route = next(r for r in self.routes if r["legacy_id"] == "ore_mt")
        item = entry("20", "FORMAL_SELECTION", category="MEASURED_INDICATED_INFERRED_TOTAL")
        target = add_formal(project, route["target"], item, route)
        self.assertEqual(target, "mre_status")
        self.assertEqual(project["entries"]["mi_ore_mt"], [])
        self.assertEqual(project["mre_details"][0]["badges"], ["TOTAL_ONLY"])
        mi = entry("5", "FORMAL_SELECTION", category="MEASURED_INDICATED_TOTAL")
        self.assertEqual(add_formal(project, route["target"], mi, route), f"mi_{RESOURCE['ore_mt']}")
        self.assertEqual(project["entries"]["mi_ore_mt"], [mi])

    def test_no_mre_counts_as_display_determined_only_under_first_method(self):
        sample = {"project_id": PROJECT, "cells": {c["id"]: cell() for c in self.spec["columns"]}}
        sample["cells"]["mre_date"] = cell(status="NO_MRE_IN_REVIEWED_SOURCES", reason="NO_SELECTED_MRE", reviewed=[SHA])
        sample["cells"]["mre_status"] = cell([entry("已查原件未見 MRE", "REVIEWED_ORIGINALS")])
        amounts = coverage([sample], self.spec["columns"])
        excluded, included = amounts["exclude_reviewed_no_mre"], amounts["include_reviewed_no_mre"]
        self.assertEqual(excluded["core_present"], [1, 28])
        self.assertEqual(included["core_present"], [1, 29])
        self.assertEqual(excluded["core_determined"], [2, 29])
        self.assertEqual(included["core_determined"], [1, 29])
        self.assertEqual(excluded["full_grid_present"], included["full_grid_present"])

    def test_crosswalk_keeps_unverified_values_and_retired_columns(self):
        old = dict.fromkeys((r["legacy_id"] for r in self.routes), "")
        old.update(project_id=PROJECT, developer="Issuer", country="Australia", source_name="ASX")
        p = {"cells": {"developer": cell()}, "legacy_review": []}
        rows = migrate_legacy({PROJECT: p}, {"CENSUS": {PROJECT: old}}, self.routes,
                              {(PROJECT, "project_id", PROJECT): "project_name"})
        self.assertEqual({r[2]: r[5] for r in rows}, {
            "project_id": "PRESENT", "developer": "NEEDS_VERIFICATION", "country": "RETIRED", "source_name": "SOURCE",
        })
        self.assertEqual(len(p["legacy_review"]), 3)

    def test_window_logs_unreadable_pages_and_excludes_an_unreadable_image_only_file(self):
        first, second = {"kind": "pdf", "sha256": SHA}, {"kind": "pdf", "sha256": "c" * 64}
        dates = {(PROJECT, x["sha256"]): "2026-11-02" for x in (first, second)}
        survey = SimpleNamespace(
            pages=lambda sha: ("Exploration. JORC appendix.", "Image") if sha == SHA else ("",),
            readable_pages=lambda sha: (1,) if sha == SHA else (),
        )
        result = audit_mre_window([first, second], dates, survey, PROJECT, "2026-12-01")
        self.assertTrue(result["no_mre_in_reviewed_sources"])
        self.assertEqual(result["reviewed"][0]["excluded_pages"], [2])
        self.assertEqual(result["excluded"][0]["pages"], [1])

    def test_window_retains_positive_text_on_image_page_and_blocks_missing_edition(self):
        one, two = {"kind": "pdf", "sha256": SHA}, {"kind": "pdf", "sha256": "c" * 64}
        dates = {(PROJECT, x["sha256"]): "2026-11-02" for x in (one, two)}
        for contents in (("Original contains an Inferred Mineral Resource Estimate",), ()):
            survey = SimpleNamespace(pages=lambda sha: ("Exploration",) if sha == SHA else contents,
                                     readable_pages=lambda sha: (1,) if sha == SHA else ())
            result = audit_mre_window([one, two], dates, survey, PROJECT, "2026-12-01")
            self.assertFalse(result["no_mre_in_reviewed_sources"])

    def filed_report_window(self, *, written="November 2024", end="22 August 2024", captured="2026-11-28",
                            title="EL33000", qualified_sha=SHA, published=None):
        edition = {"kind": "pdf", "sha256": SHA, "project_ids": [PROJECT], "receipt_sha256": "c" * 64,
                   "final_url": "https://geoscience.nt.gov.au/gemis/server/api/core/bitstreams/"
                                "96bd706a-287d-48dc-86f8-37301544145e/content"}
        cover = (f"Example Project\nPartial Relinquishment Report\n{title}\n09 August 2022- {end}\n"
                 f"Title Holder: Test Pty Ltd\nDate of Report: {written}")
        document = PDFDocument(SHA, (cover,), "test-layout")
        survey = SimpleNamespace(document=lambda _: document, pages=lambda _: document.pages, readable_pages=lambda _: (1,))
        registry = {PROJECT: SimpleNamespace(project_id=PROJECT, name="Example Project — historical EL33000 exploration",
                                             developer="Test Pty Ltd")}
        time = SimpleNamespace(status="ELIGIBLE", source_sha256=qualified_sha, cutoff="2026-12-01",
                               earliest_proven_public_date=captured, publication_date=published,
                               decision_id="decision", matching_evidence_ids=("proof",))
        return audit_mre_window([edition], {}, survey, PROJECT, "2026-12-01", registry=registry,
                                qualified={edition["receipt_sha256"]: time})

    def test_filed_report_evidence_proves_window_membership_without_a_publication_day(self):
        result = self.filed_report_window()
        self.assertTrue(result["no_mre_in_reviewed_sources"])
        evidence = result["reviewed"][0]["date_window_evidence"]
        self.assertEqual(evidence["authored_lower_bound"], "2024-11-01")
        self.assertEqual(evidence["exact_public_by"], "2026-11-28")
        self.assertEqual(evidence["report_date"], "2024-11")
        self.assertNotIn("publication_date", evidence)

    def test_filed_report_requires_same_scope_edition_and_consistent_dates_inside_window(self):
        for args in ({"written": "December 2023", "end": "21 November 2023"}, {"end": "14 August 2025"},
                     {"captured": "2026-12-02"}, {"captured": "2024-10-31"}, {"title": "EL33004"},
                     {"qualified_sha": "d" * 64}, {"published": "2022-03-18"}):
            with self.subTest(args=args):
                result = self.filed_report_window(**args)
                self.assertFalse(result["no_mre_in_reviewed_sources"])
                self.assertEqual(result["excluded"][0]["reason"], "PUBLICATION_DATE_UNBOUND")

    def test_resource_window_separates_reported_resources_from_standard_wording(self):
        pages = (
            "JORC Code for Reporting of Exploration Results, Mineral Resources and Ore Reserves.\n"
            "Exploration for and Evaluation of Mineral Resources.",
            "Member entities\nExample Mineral Resources Pte Ltd\n12 shares",
            "Reporting of Exploration Results, Mineral Resources and Ore Reserves. The Mineral Resource Estimate is 10 Mt.",
            "Example Mineral Resources Pte Ltd reported a JORC Mineral\nResource of 15 Mt.",
        )
        possible, exclusions = resource_window_mentions(pages)
        self.assertEqual(possible, [3, 4])
        self.assertEqual([entry["physical_page"] for entry in exclusions], [1, 2, 3, 4])
        self.assertEqual(exclusions[1]["quotes"], ["Mineral Resources Pte Ltd"])

    def test_competent_person_attribution_does_not_hide_a_reported_estimate(self):
        attribution = ("The information in the report above that relates to Exploration Results, Exploration Targets "
                       "and Mineral Resources is based on information compiled by an external expert.")
        pages = (attribution, attribution + "\nAn Inferred Mineral Resource estimate of 10 Mt is reported.")
        matches, exclusions = resource_window_mentions(pages)
        self.assertEqual(matches, [2])
        self.assertEqual([page["physical_page"] for page in exclusions], [1, 2])

    def test_historical_exploration_entity_name_does_not_hide_a_separate_estimate(self):
        company = "EL7 - Horizon Exploration Mineral Resources Australia, 1972: conducted preliminary sampling of groundwater."
        estimate = "An Inferred Mineral Resource Estimate of 12 Mt is reported for the current project."
        matches, exclusions = resource_window_mentions((company, company + "\n" + estimate, estimate))
        self.assertEqual(matches, [2, 3])
        self.assertEqual([page["physical_page"] for page in exclusions], [1, 2])

    def test_prospective_language_keeps_separate_published_estimates(self):
        prospective = ("Progressed maiden Mineral Resource Estimate (“MRE”) and Phase 2 metallurgical "
                       "optimisation work on the Example Reefs discovery, with the maiden MRE expected to be "
                       "completed in the coming weeks.")
        milestone = "The shares are issued upon reporting to the ASX a mineral resource in accordance with the JORC Code."
        aim = "The survey provides key structural information to inform a maiden mineral resource estimation."
        actual = "The Project's Inferred Mineral Resource estimate is 42 Mt."
        matches, exclusions = resource_window_mentions((prospective, milestone, aim, prospective + " " + actual, actual))
        self.assertEqual(matches, [4, 5])
        self.assertEqual([page["physical_page"] for page in exclusions], [1, 2, 3, 4])

    def test_other_project_scope_discounts_only_the_verified_native_section(self):
        other_pid = "AU-00000000000000000002"
        other = SimpleNamespace(project_id=other_pid, name="Neighbor Project", listing_code="NBR")
        target = SimpleNamespace(project_id=PROJECT, name="Focus Project", listing_code="FCS")
        prefix = ("Mineral Resources Statement The following information is provided in accordance with Listing Rule 5.21. "
                  "Summary Estimate of Mineral Resources for Neighbor Project as at 30 September 2023. ")
        footer = ("Competent Person Statement The Mineral Resources stated here were compiled by an expert. "
                  "The original assumptions continue to apply and have not materially changed.")
        section = prefix + "Inferred Mineral Resource of 85 Mt. " + footer
        actual = "The Focus Project has a Mineral Resource Estimate of 42 Mt."
        dates = {(PROJECT, SHA): "2026-11-02"}
        edition = {"kind": "pdf", "source_key": "native", "sha256": SHA, "project_ids": [PROJECT],
                   "url": "https://example.com/report.pdf"}

        def review(page, *, quote=section, subject=other_pid, sha=SHA):
            document = PDFDocument(sha, (page,), "native")
            survey = SimpleNamespace(pages=lambda _: document.pages, document=lambda _: document, readable_pages=lambda _: (1,))
            profile = {"schema": "census-resource-scope-sections-v1", "records": [{
                "project_id": PROJECT, "source_sha256": SHA, "subject_project_id": subject,
                "physical_page": 1, "kind": "RESOURCE_SECTION", "quote": quote,
            }]}
            return audit_mre_window([edition], dates, survey, PROJECT, "2026-12-01",
                                    registry={PROJECT: target, other_pid: other}, scope_profile=profile)

        isolated = review(section)
        self.assertTrue(isolated["no_mre_in_reviewed_sources"])
        bound = isolated["other_project_mentions"][0]["pages"][0]["bindings"][0]
        self.assertEqual((bound["subject_project_id"], bound["quote"]), (other_pid, section))
        for value in (review(section + " " + actual), review(section, subject=PROJECT),
                      review(section, sha="f" * 64), review(section.replace("85 Mt", "90 Mt")),
                      review(prefix + actual + " " + footer, quote=prefix + actual + " " + footer)):
            self.assertFalse(value["no_mre_in_reviewed_sources"])

    def test_resource_window_keeps_partial_review_pages_visible(self):
        edition = {"kind": "pdf", "sha256": SHA}
        date = {(PROJECT, SHA): "2026-11-02"}
        survey = SimpleNamespace(
            pages=lambda _: ("Noble Mineral Resources Pte Ltd", "Raster with no native words"),
            readable_pages=lambda _: (1,),
        )
        review = audit_mre_window([edition], date, survey, PROJECT, "2026-12-01")
        self.assertTrue(review["no_mre_in_reviewed_sources"])
        self.assertEqual(review["reviewed"][0]["excluded_pages"], [2])
        self.assertEqual(review["non_estimate_mentions"][0]["source_sha256"], SHA)

    def test_jorc_explanation_does_not_mask_a_reported_estimate_from_commentary(self):
        heading = f"{'Criteria':<20}{'JORC Code explanation':<70}Commentary"
        first = f"{'Logging':<20}{'logged to a level of detail to support appropriate Mineral Resource':<70}"
        second = f"{'':<20}{'estimation, mining studies and metallurgical studies.':<70}"
        commentary = "The project has a Mineral Resource estimate of 50 Mt."
        pages = (
            "\n".join((heading, first, second)),
            "\n".join((heading, first + commentary, second)),
            "\n".join((heading.replace("JORC Code explanation", "Original report text"), first, second)),
        )
        matches, exclusions = resource_window_mentions(pages)
        self.assertEqual(matches, [2, 3])
        self.assertEqual([page["physical_page"] for page in exclusions], [1, 2])
        proof, = exclusions[0]["jorc_explanation"]
        self.assertIn("Mineral Resource estimation", proof["quote"])
        self.assertEqual(len(proof["quote"].split()), len(proof["native_word_spans"]))

    def test_split_accounting_standard_keeps_the_adjacent_resource_signal(self):
        heading = f"{'Key audit matter':<67}How our audit addressed the key audit matter"
        first = f"{'In accordance with AASB 6 Exploration for and':<67}Our work included"
        second = "Evaluation of Mineral Resources, the Group is"
        reported = "The Inferred Mineral Resource estimate is 50 Mt."
        pages = (
            "\n".join((heading, first, second)),
            "\n".join((heading, first, f"{second:<67}{reported}")),
            "\n".join(("Unidentified report heading", first, second)),
        )
        matches, exclusions = resource_window_mentions(pages)
        self.assertEqual(matches, [2, 3])
        self.assertEqual([page["physical_page"] for page in exclusions], [1, 2])
        standard, = exclusions[0]["accounting_standard"]
        self.assertEqual(standard["quote"], "AASB 6 Exploration for and Evaluation of Mineral Resources")
        self.assertEqual(len(standard["quote"].split()), len(standard["native_word_spans"]))

    def test_portfolio_table_requires_same_document_asset_scope(self):
        project = SimpleNamespace(project_id=PROJECT, name="Focus Project", listing_code="FCS")
        caption = "Table 2: Neighbor Deposit Mineral Resource Estimate Summary (3% HM cut-off)"
        subject = "The Coastal Project contains titanium mineralisation at the Neighbor Prospect"
        heading = "FOCUS PROJECT"
        dates = {(PROJECT, SHA): "2026-11-02"}
        edition = {"kind": "pdf", "source_key": "native", "sha256": SHA, "project_ids": [PROJECT],
                   "url": "https://example.com/report.pdf"}

        def review(table, scope_subject=subject, pin=SHA):
            document = PDFDocument(SHA, (heading, scope_subject, table), "native")
            survey = SimpleNamespace(pages=lambda _: document.pages, document=lambda _: document,
                                     readable_pages=lambda _: (1, 2, 3))
            profile = {"schema": "census-resource-scope-sections-v1", "records": [], "portfolio_scope_records": [{
                "project_id": PROJECT, "source_sha256": pin, "subject_scope": "Neighbor",
                "target_heading": {"physical_page": 1, "quote": heading},
                "subject_context": {"physical_page": 2, "quote": subject},
                "statements": [{"physical_page": 3, "quote": caption}],
            }]}
            return audit_mre_window([edition], dates, survey, PROJECT, "2026-12-01",
                                    registry={PROJECT: project}, scope_profile=profile)

        bound = review(caption)
        self.assertTrue(bound["no_mre_in_reviewed_sources"])
        binding, = bound["other_project_mentions"][0]["pages"][0]["bindings"]
        self.assertEqual(binding["subject_scope"], "Neighbor")
        for unsafe in (review(caption + "\nThe Focus Mineral Resource estimate is 20 Mt."),
                       review(caption, scope_subject="Another company mentioned Neighbor."),
                       review(caption, pin="f" * 64), review(caption.replace("Neighbor", "Focus"))):
            self.assertFalse(unsafe["no_mre_in_reviewed_sources"])

    def test_contingent_issuer_option_does_not_turn_a_threshold_into_an_estimate(self):
        condition = ("subject to EXM shareholder approval and EXM releasing to the ASX a JORC compliant "
                     "Mineral Resource Estimation (MRE) of 20 million tonnes")
        actual = "The project has a Mineral Resource estimate of 50 Mt."
        matches, exclusions = resource_window_mentions((
            condition, condition + "\n" + actual,
            condition.replace("EXM releasing", "OTH releasing"), actual,
        ))
        self.assertEqual(matches, [2, 3, 4])
        self.assertEqual([page["physical_page"] for page in exclusions], [1, 2])

    def test_study_page_needs_a_distinct_asset_and_a_page_heading(self):
        focus = SimpleNamespace(project_id=PROJECT, name="Focus Project", listing_code="EXM")
        subject = "Neighbor Gold Project"
        cover = "The Neighbor Gold Heap Leach Project\nScoping Study Results"
        ownership = "Processing ore at the 100%-owned Neighbor Gold Project (M52/101) is technically viable."
        portfolio = "ASX Code EXM\nNEIGHBOR GOLD\nFOCUS BASE METALS"
        standard_page = "ISSUER INC\nNEIGHBOR GOLD PROJECT\nThe Mineral Resource Estimate is 50 Mt."
        edition = {"kind": "pdf", "source_key": "native", "sha256": SHA, "project_ids": [PROJECT],
                   "url": "https://example.com/report.pdf"}
        dates = {(PROJECT, SHA): "2026-11-02"}
        record = {"project_id": PROJECT, "source_sha256": SHA, "subject_scope": subject, "tenement": "M52/101",
                  "physical_pages": [2], "cover": {"quote": cover.splitlines()[0]},
                  "ownership": {"physical_page": 3, "quote": ownership},
                  "portfolio": {"physical_page": 4, "subject_quote": "NEIGHBOR GOLD",
                                "target_quote": "FOCUS BASE METALS"}}

        def review(page=standard_page, named_portfolio=portfolio):
            document = PDFDocument(SHA, (cover, page, ownership, named_portfolio), "native")
            survey = SimpleNamespace(pages=lambda _: document.pages, document=lambda _: document,
                                     readable_pages=lambda _: (1, 2, 3, 4))
            profile = {"schema": "census-resource-scope-sections-v1", "records": [], "study_scope_records": [record]}
            return audit_mre_window([edition], dates, survey, PROJECT, "2026-12-01",
                                    registry={PROJECT: focus}, scope_profile=profile)

        accepted = review()
        self.assertTrue(accepted["no_mre_in_reviewed_sources"])
        binding = accepted["other_project_mentions"][0]["pages"][0]["bindings"][0]
        self.assertEqual((binding["subject_scope"], binding["subject_tenement"]), (subject, "M52/101"))
        self.assertEqual(binding["study_scope_evidence"]["portfolio_target"]["quote"], "FOCUS BASE METALS")
        self.assertFalse(review(standard_page.replace("NEIGHBOR GOLD PROJECT", "ISSUER OVERVIEW"))["no_mre_in_reviewed_sources"])
        self.assertFalse(review(standard_page + "\nThe Focus Project has a new Mineral Resource Estimate.")["no_mre_in_reviewed_sources"])
        self.assertFalse(review(named_portfolio=portfolio.replace("ASX Code EXM", "ASX Code OTH"))["no_mre_in_reviewed_sources"])

    def test_legacy_exchange_identifier_does_not_assert_current_listing(self):
        project = {"project_id": PROJECT, "entries": {"listing": [], "developer": []}}
        registry = SimpleNamespace(listing_code="OLD", developer=None)
        links = {}
        add_registered_identifiers(project, {"asx_code": "OLD"}, registry, SHA, links)
        item = project["entries"]["listing"][0]
        self.assertEqual(item["value"], "OLD")
        self.assertEqual(item["context"]["listing_status"], "NOT_ASSERTED")
        self.assertNotIn("VERIFIED", item["badges"])
        self.assertEqual(links[PROJECT, "asx_code", "OLD"], "listing")

    def test_legacy_forecast_requires_exact_scenario_and_product_basis(self):
        column = "forecast_annual_output"
        item = entry("3,400 tpa", "FORECAST", basis="NDPR_OXIDE", context={"scenario_label": "Base case"})
        project = {"project_id": PROJECT, "entries": {column: [item], "product": []}}
        bad = {"forecast_ndpr_t_per_year": "3,400 tpa (Expansion)", "forecast_treo_t_per_year": "3,400 tpa"}
        links = {}
        link_legacy_forecasts(project, bad, links)
        self.assertFalse(links)
        value = "3,400 tpa (Base case)"
        link_legacy_forecasts(project, {"forecast_ndpr_t_per_year": value}, links)
        self.assertEqual(links[PROJECT, "forecast_ndpr_t_per_year", value], column)
        self.assertEqual(item["legacy_snapshot_values"], [value])

    def test_legacy_replacement_requires_a_readable_route_for_every_value(self):
        project = {"cells": {"listing": cell([entry("OLD", "LEGACY_EXCHANGE_IDENTIFIER")])},
                   "legacy_review": [{"view": "WEBSITE", "legacy_id": "country", "value": "Australia"}]}
        raw = [["WEBSITE", PROJECT, "asx_code", "OLD", "listing", "PRESENT", ""],
               ["WEBSITE", PROJECT, "country", "Australia", "", "RETIRED", ""]]
        validate_website_routes({PROJECT: project}, raw, 2)
        project["legacy_review"].clear()
        with self.assertRaises(ValueError):
            validate_website_routes({PROJECT: project}, raw, 2)

    def test_recovery_binds_only_the_exact_pdf_and_the_original_official_locator(self):
        from tempfile import TemporaryDirectory
        from zoneinfo import ZoneInfo
        from au_ree_v3.census_display_evidence import recovered_exploration_edition
        from au_ree_v3.census_display_recovery import recovered_display_editions
        from au_ree_v3.contracts import canonical_json
        from au_ree_v3.public_source_intake import RECEIPT_SCHEMA
        from au_ree_v3.sources import ContentStore

        url = "https://announcements.asx.com.au/asxpdf/20240321/pdf/061qm87971z2zx.pdf"
        with TemporaryDirectory() as tmp:
            store = ContentStore(Path(tmp))
            payload = b"%PDF exact retained bytes"
            sha = store.put(payload)
            edition = {"url": url, "final_url": url, "sha256": sha, "receipt_sha256": SHA,
                       "kind": "pdf", "publication_date": None,
                       "acquired_at": "2026-11-30T15:00:00+00:00"}
            at = "2026-12-02T07:31:42+00:00"
            row = {"url": url, "status": "FETCHED", "resources": {}, "browser": None, "response": {
                "sha256": sha, "bytes": len(payload), "final_url": url, "http_status": 200,
                "response_mime": "application/pdf", "at": at,
            }}
            receipt = store.put(canonical_json({"schema": RECEIPT_SCHEMA, "entries": [row]}).encode())
            timezone = ZoneInfo("Asia/Taipei")
            rebound, (proof,) = recovered_exploration_edition(edition, receipt, store, timezone)
            self.assertEqual((rebound["acquired_at"], rebound["receipt_sha256"]), (at, receipt))
            self.assertEqual(proof.public_on, "2024-03-21")
            wrong = {**edition, "sha256": "a" * 64}
            self.assertEqual(recovered_exploration_edition(wrong, receipt, store, timezone), (None, ()))
            redirected = {**edition, "url": url.replace("announcements.", "www.")}
            self.assertEqual(recovered_exploration_edition(redirected, receipt, store, timezone)[0], rebound)
            mutated = {**edition, "same_url_predecessor_sha256": "c" * 64}
            with self.assertRaises(ValueError):
                recovered_exploration_edition(mutated, receipt, store, timezone)
            sources = {PROJECT: [edition, wrong, mutated]}
            survey = type("Survey", (), {"cas": store})()
            self.assertEqual(recovered_display_editions(sources, survey, timezone, "2024-03-20", {}, (receipt,)), {})
            recovered = recovered_display_editions(sources, survey, timezone, "2024-03-21", {}, (receipt,))
            self.assertEqual(set(recovered), {SHA})
            self.assertEqual(recovered[SHA][1].publication_date, "2024-03-21")
