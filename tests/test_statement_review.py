"""Physical retrieval cannot grant a deposit identity, a date or a research use."""

from collections import defaultdict
from datetime import date
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from zoneinfo import ZoneInfo

from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.sources import ContentStore, HttpResult, IntegrityError, capture_edition
from research.census_recovery import document_benchmark as benchmark
from research.census_recovery import estimate_links, statement_panels as panels, statement_review as review

NAMES = {"east": re.compile("East", re.I), "west": re.compile("West", re.I)}
TITLE = "Table 1: East Mineral Resource Estimate"
BODY = "\nCategory      Tonnes     TREO\n                Mt        %\nInferred       4.3       1.34"
NOTE = "East mineral resource estimation as of June 30, 2025."
DAY = "2026-12-15"


def anchors(*pages):
    return list(panels.period_anchors(pages, 1, NAMES, "east", DAY))


class CaptureTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = CensusSourceSurvey([], self.root / "baseline")
        self.store = ContentStore(self.root / "new")

    def capture(self, day, key):
        url = f"https://example.org/{key}.pdf"
        payload = b"%PDF-1.4\n" + key.encode() + b"\n%%EOF"
        seed = dict(
            source_key=key,
            source_keys=[key],
            references=[],
            url=url,
            project_ids=["east"],
            historical_sha256=[],
            kind="pdf",
        )
        resp = HttpResult("FETCHED", url, day + "T00:00:00+00:00", 200, "application/pdf", payload)
        profile = SimpleNamespace(timezone=ZoneInfo("Asia/Taipei"), research_cutoff=date.fromisoformat(DAY))
        _, edition = capture_edition(seed, resp, self.store, profile, defaultdict(list), defaultdict(list))
        return edition["sha256"]

    def test_pins_temporal_recheck_and_integrity(self):
        good = self.capture(DAY, "good")
        late = self.capture("2026-12-16", "late")
        self.capture(DAY, "unrequested")
        pins = [{"sha256": good, "original": late}]
        view = review.ReferenceSurvey(self.base, self.store.root, pins, DAY)
        self.assertEqual(set(view.editions), {good})
        self.assertEqual(dict(self.base.editions), {})
        self.assertFalse(view.editions[good][0]["temporal_decision"]["publication_date"])
        self.store.path(good).write_bytes(b"damaged")
        with self.assertRaises(IntegrityError):
            review.ReferenceSurvey(self.base, self.store.root, pins, DAY)

    def test_period_search_retains_all_summary_and_detail_witnesses(self):
        a, b = self.capture(DAY, "a"), self.capture(DAY, "b")
        view = review.ReferenceSurvey(self.base, self.store.root, [{"sha256": a, "original": b}], DAY)
        entries = {a: [TITLE + " June 2024" + BODY] * 2, b: [TITLE + BODY + "\n" + NOTE]}
        view.pages = entries.get
        pairs = [("east", a, b)]
        (edge,) = estimate_links.period_conflicts(pairs, view, NAMES, DAY)
        self.assertFalse(edge["projection_allowed"])
        self.assertEqual(len(edge["anchor"]["tables"]), 3)
        entries[a].append(TITLE + " June 2025" + BODY)
        self.assertEqual(list(estimate_links.period_conflicts(pairs, view, NAMES, DAY)), [])
        view.editions[b][0]["project_ids"] = []
        self.assertIsNone(review.distinct_periods(view, NAMES, "east", (a, 1), (b, 1), DAY))


class TableReviewTests(unittest.TestCase):
    def test_notes_and_month_precision(self):
        (item,) = anchors(TITLE + BODY, "Table 1 (Cont’d)\n" + NOTE)
        self.assertEqual(item["period"], "2025-06")
        self.assertEqual(item["notes"][0]["page"], 2)
        self.assertEqual(anchors(TITLE + " June 2024" + BODY)[0]["notes"], [])
        self.assertFalse(anchors(TITLE + " December 2026" + BODY))
        self.assertFalse(anchors(TITLE + " June 2023" + BODY + "\n" + NOTE))
        self.assertFalse(anchors(TITLE + " 2023" + BODY + "\n" + NOTE))
        self.assertFalse(anchors(TITLE + BODY + "\n" + NOTE + "\n" + NOTE.replace("2025", "2026")))

    def test_do_not_cross_a_panel_or_use_a_publication_date(self):
        for second in (
            "Notes:",
            "Notes to Table 1.2",
            "Table 1 content",
            "Table 10 continued",
            "Table 3\nTable 1 continued",
            "Table 1 continued\nOre Reserves",
        ):
            with self.subTest(second=second):
                self.assertFalse(anchors(TITLE + BODY, second + "\n" + NOTE))
        for note in (
            NOTE.replace("East", "West"),
            NOTE.replace("as of", "published"),
            NOTE.replace("2025", "2027"),
            "Year ended June 30, 2025",
        ):
            self.assertFalse(anchors(TITLE + BODY + "\n" + note))

    def test_no_identity_or_scientific_role_from_cooccurrence(self):
        page = "East sampling program\nTable 2: West Mineral Resource June 2024" + BODY
        result = panels.inspect_original([page], NAMES, "east", DAY)
        self.assertEqual(result["cautions"][0]["projects"], ["west"])
        self.assertFalse(result["periods"])
        self.assertFalse(result["projection_allowed"])
        self.assertFalse(anchors(TITLE.replace("East", "West and East") + BODY + "\n" + NOTE))

    def test_split_unit_rows_never_replace_or_guess(self):
        page = BODY.replace("Mt        %", "Mt\n                          %")
        values = list(panels.classified_tokens([page]))
        self.assertCountEqual([(v["raw"], v["unit"]) for v in values], [("4.3", "Mt"), ("1.34", "%")])
        self.assertFalse(any(v["projection_allowed"] for v in values))
        self.assertEqual(list(panels.supplement_values([page], values)), [])
        self.assertFalse(list(panels.classified_tokens([page.replace("Inferred", "Table 2\nInferred")])))
        self.assertFalse(
            list(panels.classified_tokens([page.split("Inferred")[0], "TREO\nInferred       4.3       1.34"]))
        )

    def test_no_credit_for_wrong_unit_duplicate_or_missing_document(self):
        value = dict(page=2, line=4, column=10, raw="3.0", unit="%")
        labels = dict(expected={"id": dict(source="h", **value)})
        for rows, status in (
            ([], "missed"),
            ([dict(value, unit="ppm")], "wrong value or unit"),
            ([value, value], "ambiguous"),
            ([value], "correct"),
        ):
            result = dict(schema="physical-unit-search-v1", sources={"h": dict(values=rows)})
            self.assertEqual(benchmark.grade_locations(result, labels)["scores"], {status: 1})
        with self.assertRaises(ValueError):
            benchmark.grade_locations(dict(result, sources={}), labels)

    def test_frozen_geometry_partitions_are_disjoint(self):
        def load(name):
            return json.loads((Path("tests/fixtures") / name).read_bytes())

        dev, held = [
            load(f"geometry_{partition}_v1.json")["expected"] for partition in ("development", "holdout")
        ]
        self.assertEqual((len(dev), len(held)), (69, 66))
        for key in ("issuer", "source"):
            self.assertTrue({c[key] for c in dev.values()}.isdisjoint(c[key] for c in held.values()))
        prior = load("document_questions_v1.json")
        self.assertTrue({c["issuer"] for c in held.values()}.isdisjoint(q["group"] for q in prior))
        self.assertTrue(
            {c["source"] for c in held.values()}.isdisjoint(
                h for q in prior for h in (q["sha256"], q.get("original"))
            )
        )
        self.assertEqual(len(load("table_continuations_v1.json")), 56)
        unseen = load("geometry_unseen_v1.json")["expected"]
        self.assertEqual(len(unseen), 150)
        transfer = load("geometry_general_v1.json")["expected"]
        self.assertEqual(len(transfer), 25)
        for key in ("issuer", "source"):
            earlier = {c[key] for group in (dev, held, unseen) for c in group.values()}
            self.assertTrue(earlier.isdisjoint(c[key] for c in transfer.values()))
        self.assertTrue({c["issuer"] for c in transfer.values()}.isdisjoint(q["group"] for q in prior))
        for key in ("issuer", "source"):
            earlier = {c[key] for group in (dev, held) for c in group.values()}
            self.assertTrue(earlier.isdisjoint(c[key] for c in unseen.values()))
        self.assertTrue({c["issuer"] for c in unseen.values()}.isdisjoint(q["group"] for q in prior))

    def test_merged_rotated_and_spaced_mass_headers(self):
        body = "Mineral Resource Estimate\nClassification  Tonnes (Mt)            TREO (ppm)\n"
        row = "Inferred            123                    456"
        for title in (body, body.replace("Tonnes (Mt)", "     (M t) ")):
            values = list(panels.classified_tokens([title + row]))
            self.assertEqual([(v["raw"], v["unit"]) for v in values], [("123", "Mt"), ("456", "ppm")])
            self.assertTrue(all(not v["projection_allowed"] for v in values))
        rotated = "TREO\nClassification\n                Tonnes (Mt)\n" + "\n" * 37 + row
        self.assertEqual([v["raw"] for v in panels.classified_tokens([rotated])], ["123"])
        self.assertFalse(list(panels.classified_tokens([rotated.replace("Tonnes", "threshold before")])))

    def test_second_panel_cannot_borrow_unit_and_oxide_labels_can_share_unit_row(self):
        body = "TREO\n                Mt        %       TiO2    ZrO2\n"
        row = "Total           12        2        1       3"
        page = body + row + "\n % of total HM\n              La2O3     CeO2\n" + row
        self.assertEqual(
            [(r["raw"], r["line"]) for r in panels.classified_tokens([page])], [("12", 3), ("2", 3)]
        )
        conflict = "TREO\n                Mt\n                 kt\n" + row
        self.assertFalse(list(panels.classified_tokens([conflict])))

    def test_recheck_by_row_ordinal_without_reusing_reader_unit(self):
        text = "2024  Inferred  4  4"
        value = dict(category_token="Inferred", column=len(text), raw="4", unit="Mt")
        words = [(x, 60, x + 5, 64, w) for x, w in [(1, "2024"), (10, "Inferred"), (45, "4"), (80, "4")]]
        words.append((80, 12, 85, 16, "(ppm)"))
        check = benchmark.check_visual_unit
        self.assertEqual(check(words, text, value)["status"], "unit disagreement")
        self.assertEqual(check(words, text, dict(value, unit="ppm"))["status"], "supported")
        self.assertEqual(check(words, text, dict(value, column=2))["status"], "unresolved row")
        panel = [(10, 31, 20, 35, "Classification"), (40, 31, 47, 35, "(Mt)")]
        blocked = check(words + panel, text, value)
        self.assertEqual(blocked["status"], "intervening section")
        self.assertIn("rejected_header", blocked)
        blocker = [(10, 31, 20, 35, "Table")]
        self.assertEqual(check(words + blocker, text, value)["status"], "intervening section")
        self.assertEqual(check(words + [(81, 20, 85, 24, "%")], text, value)["status"], "competing headers")

    def test_tenure_name_cannot_supply_neighbouring_resource_section(self):
        page = "East EL 300\nSummary estimate of Mineral Resources for West" + BODY
        result = panels.page_context(page, NAMES, "east", "APP")
        self.assertEqual(result["reason"], "another project section")
        self.assertFalse(result["projection_allowed"])
        self.assertEqual(result["titles"][0]["subjects"], ["west"])
        self.assertEqual(result["tokens"], 2)

    def test_different_issuer_only_directs_search_not_transfer(self):
        text = "East    22/05/2024\nOther Metals    ASX   XYZ\nJORC 2012"

        def refs(body):
            return list(panels.peer_references(body.splitlines(), NAMES["east"], "APP"))

        self.assertEqual(refs(text)[0]["day"], "2024-05-22")
        for old, new in [
            ("22/", "02/"),
            ("22/", "32/"),
            ("XYZ", "APP"),
            ("XYZ", "XYZ ASX: ZZZ"),
            ("2024", "2024 23 May 2024"),
        ]:
            self.assertFalse(refs(text.replace(old, new)))
        raw = "East Mineral Resources\nASX: XYZ  JORC 2012  12 Oct 2025" + BODY
        survey = SimpleNamespace(pages=lambda h: [raw])
        idx = {"h": dict(aliases={"east": [1]})}
        idx.update({h: dict(aliases={}) for h in ["original", "disputed", "other"]})
        records = {
            h: dict(clock=dict(day="2025-10-12", conflict=h == "disputed"))
            for h in ["h", "original", "disputed", "other"]
        }
        projects = {p: SimpleNamespace(listing_code=t) for p, t in [("east", "APP"), ("west", "XYZ")]}
        owners = {"h": {"east"}, "original": {"west"}, "disputed": {"west"}, "other": {"east"}}

        def search(reviewed):
            return list(
                review.related_sections(survey, idx, {"east": {}}, records, projects, NAMES, owners, reviewed)
            )

        found = search(set())[0]
        peers = found["sections"][0]["peer_dates"]
        self.assertEqual(
            peers[0]["search_only"], [dict(sha256="original", registered=["west"], mentioned=[])]
        )
        self.assertFalse(found["projection_allowed"])
        self.assertEqual(search({("east", "h")}), [])

    def test_mass_denominator_and_fused_leading_quantity(self):
        for label in ("(g/t)", "kg / t", "g/t"):
            cell = dict(unit="t", role="ore_mt", unit_label=dict(line=1, end_column=len(label)))
            self.assertEqual(review.aligned_mass_unit([label], {}, cell), (None, None))
        page = "JORC\n                 (Mt)        (g/t)\nInferred 12.50   0.25         1.3"
        self.assertEqual(list(panels.classified_tokens([page])), [])

    def test_complete_strip_cannot_skip_unknown_units_or_separator_gaps(self):
        head = "TREO\n          (Mt)   (g/t)   (ppm) (ppm) (ppm)"
        row = "Total     4.1    3.1     0.01 0.02 0.03"
        result = list(panels.classified_tokens([head + "\n" + row]))
        self.assertEqual(
            [(v["raw"], v["unit"]) for v in result],
            [("4.1", "Mt"), ("0.01", "ppm"), ("0.02", "ppm"), ("0.03", "ppm")],
        )
        for changed in [row.replace("3.1", "-  "), row.replace("0.02", "    "), row.replace("0.02", "1 234")]:
            hits = list(panels.classified_tokens([head + "\n" + changed]))
            self.assertNotIn("complete unit sequence", [v["method"] for v in hits])

    def test_ambiguous_day_or_another_issuer_cannot_bridge_rows(self):
        t = ["East", "ASX: BBB  12/03/2024 JORC 2012", "ASX: CCC 12 March 2024"]
        self.assertFalse(list(panels.peer_references(t, NAMES["east"], "AAA")))

    def test_no_duplicate_per_role_denominator(self):
        qs = [dict(id="q", kind="phrase", group="a", partition="development", sha256="h")]
        gold = {"q": dict(expected=dict(semantic="grade"))}
        predictions = dict(
            schema=benchmark.VERSION,
            questions=benchmark.digest(benchmark.as_json(qs)),
            outputs={"q": dict(answer=dict(semantic="grade"))},
        )
        scores = benchmark.score(qs, predictions, gold)["scores"]
        self.assertEqual(scores["role grade.semantic"]["n"], 1)
