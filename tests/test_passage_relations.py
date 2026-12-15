"""The offline benchmark must not confer display rights."""

from pathlib import Path
import json
import re
import unittest

from research.census_recovery.document_ranking import anchors, fusion, lexical, ranks
from research.census_recovery.layout_review import bands, matches, numbers
from research.census_recovery.passage_relations import heading_links, locate, physical_span
from research.census_recovery.reported_context import passage_entry


NAME = re.compile(r"\bExample\b", re.I)
FIELDS = {"deposit_type", "product"}
EXAMPLE = "The Example project contains the Forest deposit. Forest is a hard trachyte."


class PassageRelationsTest(unittest.TestCase):
    def test_same_named_deposit_and_distinct_host_are_required(self):
        hit, = locate(EXAMPLE, NAME, FIELDS)
        self.assertEqual(("Forest", "trachyte", EXAMPLE), (hit["via"], hit["term"], hit["quote"]))
        for fake in ("Forest is near a trachyte.", "Forest is not granite.", "Helen is a granite.",
                     "Forest is possibly a granite.", "Nearby Forest is a granite."):
            with self.subTest(fake=fake):
                self.assertFalse(list(locate(EXAMPLE.split(". ")[0]+". "+fake, NAME, FIELDS)))
        self.assertFalse(list(locate(EXAMPLE.replace("Forest deposit", "Forest and North deposits"), NAME, FIELDS)))
        self.assertFalse(list(locate(EXAMPLE.replace("contains", "is adjacent to"), NAME, FIELDS)))

    def test_local_underlying_strata_only(self):
        text = "The Example project covers six leases. The project area is underlain by weathered granites."
        hit, = locate(text, NAME, FIELDS)
        self.assertEqual("weathered granites", hit["term"])
        self.assertFalse(list(locate(text.replace("leases.", "leases and the West project."), NAME, FIELDS)))
        self.assertFalse(list(locate(text.replace("leases.", "leases. Another project lies west."), NAME, FIELDS)))

    def test_title_and_full_opening_for_short_model_subject(self):
        title = re.compile("Example Uranium")
        page = ("Example Uranium-Rare Earth Project, South Australia The Company’s "
                "wholly owned Example project is located on a hill. "
                "Example shows potential to host ionic clay REEs. Another paragraph.")
        hit, = heading_links(page, title, FIELDS)
        self.assertEqual(("EXPLORATION_MODEL", "ionic clay REEs"), (hit["role"], hit["term"]))
        for variant in (page.replace("Example project", "Another project"),
                        page.replace("Example shows", "Another shows"),
                        page.replace("Example shows", "Example never shows")):
            self.assertFalse(list(heading_links(variant, title, FIELDS)))

    def test_product_is_conditional_only_and_requires_original(self):
        text = ("Mineralisation at Example may be amenable to a simple gravity separation "
                "circuit to produce a monazite-rich heavy mineral concentrate.")
        hit, = locate(text, NAME, FIELDS)
        self.assertEqual("PROPOSED_PRODUCT", hit["role"])
        self.assertFalse(list(locate(text.replace("may", "may not"), NAME, FIELDS)))
        self.assertFalse(list(locate(text.replace("Example", "Example and Central"), NAME, FIELDS)))
        hit.update(page=2, relation={"conditional": True})
        edition = dict(sha256="a"*64, final_url="https://example.org/doc.pdf", receipt_sha256="b"*64,
                       temporal_decision={"publication_date": "2026-01-01"})

        class Survey:
            def witness(self, h, n, quote):
                return quote == text and n == 2

            class cas:
                @staticmethod
                def read(key):
                    return b"receipt"

        result = passage_entry("P", hit, edition, Survey())
        self.assertIn("非投產", result["value"])
        meta = result["evidence"]["metadata"]
        self.assertTrue(meta["display_only"])
        self.assertFalse(meta["formal"] or meta["mcda_eligible"])
        with self.assertRaises(ValueError):
            passage_entry("P", dict(hit, page=1), edition, Survey())

    def test_page_geometry_disallows_cross_column_joins_and_duplicate_quotes(self):
        first, second = EXAMPLE.split(". ")
        block = (0, 10, 150, 20, first+".")
        other = (2, 23, 150, 37, second)
        self.assertEqual(len(physical_span([block, other], EXAMPLE)), 2)
        self.assertIsNone(physical_span([block, (300, *other[1:])], EXAMPLE))
        self.assertIsNone(physical_span([block, (2, 59, *other[2:])], EXAMPLE))
        self.assertIsNone(physical_span([block, other, block, other], EXAMPLE))
        self.assertIsNone(physical_span([block, other], EXAMPLE.replace("hard", "soft")))


class PhysicalContextTest(unittest.TestCase):
    @staticmethod
    def occurrences(name, *pages, other=()):
        from types import SimpleNamespace
        from research.census_recovery.passage_relations import context_candidates

        projects = {j: SimpleNamespace(project_id=j, name=text)
                    for j, text in enumerate((name, *other))}
        return list(context_candidates(projects[0], projects, FIELDS, pages))

    def test_commodity_alias_is_local_and_requires_an_explicit_predicate(self):
        name = "Example Lake Li–Nb–REE Exploration Project — Issuer"
        text = "Rock chips were collected from Example Lake across outcropping granites and regolith."
        item, = self.occurrences(name, text)
        self.assertEqual(item[1:4], ("deposit_type", "REPORTED_GEOLOGY", "outcropping granites and regolith"))
        self.assertFalse(self.occurrences(name, text, other=["Example Lake East Project"]))
        for wrong in ("not collected", "collected nearby", "collected at another site across basalts, away"):
            self.assertFalse(self.occurrences(name, text.replace("collected", wrong)))
        name = "Range9 Rare-Earth-Bearing Mineral Sands Project"
        item, = self.occurrences(name, "The Range9 deposit is a mineral sands deposit.")
        self.assertEqual(item[3], "mineral sands")
        self.assertFalse(self.occurrences(name, "Range9 is near a mineral sands deposit."))

    def test_model_is_an_exploration_target_not_an_established_deposit(self):
        name = "Example REE Project"
        text = "Exploration focus for the projects:\n• Example REE (IAD)\n• Other REE (ionic clay)"
        item, = self.occurrences(name, text)
        self.assertEqual(item[2:4], ("EXPLORATION_MODEL", "IAD"))
        self.assertFalse(self.occurrences(name, text.replace("Exploration focus", "Peers")))
        self.assertFalse(self.occurrences(name, text.replace("Example REE", "Example and Other REE")))
        model = "Example Project covers a lease. The tenement hosts granites, which may be a possible host for REE mineralisation."
        item, = self.occurrences(name, model)
        self.assertEqual(item[2:4], ("EXPLORATION_MODEL", "granites"))
        self.assertFalse(self.occurrences(name, model.replace("The tenement", "The nearby tenement")))

    def test_vector_legend_requires_complete_row_and_exact_unique_opaque_colour(self):
        from research.census_recovery.passage_relations import colour_key

        def swatch(x, y):
            return dict(fill=(0.5, 0.1, 0.4), fill_opacity=1, items=[("re",)], rect=(x, y, x+10, y+10))

        row = "Plain Field 2015"
        words = [(12, 1, 28, 9, "Plain"), (30, 1, 45, 9, "Field"), (65, 1, 80, 9, "2015"),
                 (32, 81, 48, 89, "Granite"), (51, 81, 63, 89, "host"), (65, 81, 80, 89, "rock")]
        left, legend = swatch(0, 0), swatch(20, 80)
        key = colour_key(words, [left, legend], row)
        self.assertEqual(key["quote"], "Granite host rock")
        for boxes in ([left], [left, left, legend], [left, legend, swatch(20, 100)],
                      [left, dict(legend, fill=(0.5, 0.1, 0.4001))], [left, dict(legend, fill_opacity=0.6)]):
            self.assertIsNone(colour_key(words, boxes, row))
        self.assertIsNone(colour_key(words, [left, legend], "Plain 2015"))
        self.assertIsNone(colour_key(words, [left, legend], "Plain Field"))
        self.assertIsNone(colour_key(words[:-1], [left, legend], row))

    def test_historical_hole_and_primary_rock_stay_with_their_heading(self):
        name = "Lake Test REE Project"
        text = ("Historical exploration at Lake Test\n"
                "Aircore drilling in 2005 intersected a magnetic granitoid, with samples returning anomalous REE.")
        item, = self.occurrences(name, text)
        self.assertEqual(item[2:4], ("REPORTED_GEOLOGY", "magnetic granitoid"))
        for variant in (text.replace("in 2005", "in another project"), text.replace("REE", "zinc"),
                        text.replace("at Lake Test", "at Lake Test East"), text.replace("intersected", "never intersected")):
            self.assertFalse(self.occurrences(name, variant))

    def test_jorc_geology_must_be_a_continuous_named_list(self):
        name = "Example REE Project"
        header = "Criteria JORC Code explanation Commentary"
        first = header + " Geology • Deposit type, geological setting and style of • The Example Project lies inland. The Project is prospective for:"
        second = header + " • Granite hosted rare earth element mineralisation."
        item, = self.occurrences(name, first, second)
        self.assertEqual((item[0], item[2], item[5][0]), (2, "EXPLORATION_MODEL", 1))
        for pages in ((first, "Unrelated", second), (first, second.replace(header, "")),
                      (first, second.replace("•", "Drill hole information •")),
                      (first.replace("is prospective", "is not prospective"), second),
                      (first.replace("Example Project", "Example East Project"), second)):
            self.assertFalse(self.occurrences(name, *pages))

    def test_conditional_product_and_named_subdeposit_must_keep_their_qualifiers(self):
        name = "Example — Garden resource scope"
        title = "Garden deposit, located on the Example Project. "
        body = ("Metallurgical testwork has identified pathways to extract Garden’s heavy rare earth elements "
                "indicating Yttrium Oxide has the potential to be a by-product.")
        item, = self.occurrences(name, title+body)
        self.assertEqual(item[1:4], ("product", "PROPOSED_PRODUCT", "Yttrium Oxide"))
        self.assertTrue(item[4].startswith(title))
        for bad in (body, (title+body).replace("Example", "Another"), (title+body).replace("has", "has not")):
            self.assertFalse(self.occurrences(name, bad))
        text = "Example Project has development potential with rare earth products + kaolin."
        item, = self.occurrences("Example Project", text)
        self.assertEqual(item[3], "rare earth products + kaolin")
        self.assertFalse(self.occurrences("Example Project", "Whether "+text))


class ReaderAuditTest(unittest.TestCase):
    def test_indirect_document_and_project_overlap_never_enters_training(self):
        from research.census_recovery.document_ranking import route_by_field
        cases = [dict(project=p, sha256=h, field="deposit_type",
                      ranks={"bm25": 2, "minilm_passages": 1}, unseen=p == "u")
                 for p, h in [("a", "s"), ("b", "s"), ("b", "t"), ("c", "x"), ("u", "y")]]
        cases[3]["ranks"] = {"bm25": 1, "minilm_passages": 2}
        route_by_field(cases)
        self.assertEqual(len({r["reader"]["holdout"] for r in cases[:3]}), 1)
        self.assertEqual([1, 1, 1, 3, 4], [r["reader"]["references"] for r in cases])
        self.assertEqual("bm25", cases[0]["reader"]["method"])
        self.assertEqual("minilm_passages", cases[3]["reader"]["method"])
        cases[0]["ranks"].update(bm25=1, minilm_passages=2)
        route_by_field(cases)
        self.assertEqual("bm25", cases[0]["reader"]["method"])

    def test_long_page_includes_ending_and_never_skips_a_word(self):
        from research.census_recovery.document_ranking import segments
        page = " ".join(str(i) for i in range(259))
        windows = segments(page)
        self.assertEqual(windows[0].split()[-16:], windows[1].split()[:16])
        self.assertEqual(set(" ".join(windows).split()), set(page.split()))
        self.assertEqual([""], segments(""))

    def test_ranking_is_tie_aware(self):
        self.assertEqual([1.5, 1.5, 3], ranks([3, 3, 1]))
        self.assertEqual([1.5]*2, ranks(fusion([9, 0], [1, 2])))
        self.assertEqual([2, 1], ranks(lexical("ore REE", ["context", "REE ore"])))

    def test_query_never_contains_the_reference_answer(self):
        entry = {"value": "SECRET", "evidence": {"sha256": "a", "page": 3, "quote": "SECRET"}}
        from research.census_recovery.document_ranking import QUERIES
        cells = {k: {"entries": []} for k in QUERIES}
        cells["product"]["entries"].append(entry)
        board = {"projects": [dict(name="Project X", project_id="X", cells=cells)]}
        row, = anchors(board, {"a": 20})
        self.assertNotIn("SECRET", str(row))
        self.assertEqual(row["pages"].count(3), 1)
        self.assertEqual(len(row["pages"]), 6)
        self.assertTrue(set(next(anchors(board, {"a": 20}, 2))["pages"]).issubset(row["pages"]))
        self.assertFalse(list(anchors(board, {"a": 2})))

    def test_do_not_join_numbers_in_adjacent_bands_or_numbers_that_share_a_prefix(self):
        lines = bands([(8, 1, 5, "1,250"), (20, 2, 5, "5.12"), (30, 4, 5, "87")])
        self.assertTrue(matches(["1250", "5.12"], lines))
        self.assertFalse(matches(["5.12", "87"], lines))
        self.assertFalse(matches(["250"], lines))
        self.assertEqual(numbers("Fe2O3 18.50%"), ["18.50"])

    def test_shadow_typography_does_not_change_decimal_or_minus_sign(self):
        from research.census_recovery.layout_review import typography
        self.assertEqual(typography("‘target’ 80–100"), "'target' 80-100")
        self.assertNotEqual(typography("−2.5"), typography("2.5"))
        self.assertNotEqual(typography("2.5"), typography("25"))

    def test_direct_projection_entry_point_outside_repository(self):
        import os
        import subprocess
        import sys
        import tempfile
        root = Path(__file__).resolve().parents[1]
        pythonpath = os.pathsep.join(str(root / rel) for rel in ("src", "research/census_recovery"))
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, "-c",
                            "from materialize import inventory_details; inventory_details({'projects': []}, [])"],
                           cwd=tmp, env=dict(os.environ, PYTHONPATH=pythonpath), check=True)

    def test_collapsed_ocr_words_are_leads_only(self):
        from research.census_recovery.layout_review import scan_context
        hits = [{"text": "Upcoming Milestones"}, {"text": "Mineralresource estimate"}, {"text": "rare earths"}]
        self.assertEqual(scan_context(hits), {"compact_cue": True, "prospective_headline": True})
        self.assertFalse(scan_context(hits[:2])["compact_cue"])

    def test_ocr_signal_must_not_bind_a_row_or_carry_a_value(self):
        from research.census_recovery.layout_review import screen
        def span(y, text):
            return {"polygon": [[0, y], [80, y], [80, y+9], [0, y+9]], "text": text}
        cues = screen([span(1, "Example Total 50 Mt 1.1%")], {"A": NAME})
        self.assertEqual(cues, dict(registered_names=["A"], quote_candidates=0, mass_grade_lines=1))
        other = screen([span(1, "Total 50 Mt"), span(12, "1.1%")], {"A": NAME})
        self.assertEqual(other["mass_grade_lines"], 0)
        self.assertFalse(other["registered_names"])


class ReaderReceiptTest(unittest.TestCase):
    def test_source_and_trial_partitions(self):
        from research.census_recovery.materialize import digest, load

        root = Path(__file__).resolve().parents[1] / "docs/research"
        summary = json.loads((root / "round_summary_r358.json").read_bytes())
        path = root / "census_routing_r358.json.gz"
        self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
        receipt = load(path)
        trial = receipt["trial"]
        self.assertEqual(receipt["base"], trial["anchor_candidate"])
        self.assertEqual(2016, len({(x["project_id"], x["column_id"]) for x in receipt["cells"]}))
        self.assertEqual(2012, sum(not x["added"] for x in receipt["cells"]))
        proof = load(root / "census_evidence_r358.json.gz")
        self.assertEqual(4, len(proof["additions"]))
        for change in proof["additions"]:
            entry = change["entry"]
            e = entry["evidence"]
            meta = e["metadata"]
            self.assertIn(change["column_id"], ("deposit_type", "product"))
            self.assertTrue(meta["relation"]["blocks"] and meta["display_only"])
            self.assertFalse(meta["formal"] or meta["mcda_eligible"])
            self.assertIn(meta["term"], e["quote"])
            self.assertEqual(e["sha256"], meta["temporal_decision"]["source_sha256"])
            self.assertEqual(change["project_id"], meta["subject_project"])
        self.assertEqual(4, sum(v["matches"] == 1 for v in trial["confirmation"]))
        self.assertEqual({r["quote_sha256"] for r in receipt["addition"]},
                         {r["quote_sha256"] for r in trial["confirmation"]})
        scans = trial["scans"]
        self.assertEqual(495, len({(r["sha256"], r["page"]) for r in scans}))
        self.assertEqual(471, sum(r["empty"] for r in scans))
        self.assertTrue(all(len(r["text_sha256"]) == 64 and r["matched"] <= r["controls"] for r in scans))
        self.assertEqual(712, len(trial["layout"]["rows"]))
        self.assertEqual(685, sum(r["aligned"] for r in trial["layout"]["rows"]))
        for lane, scores in (("cases", "retrieval"), ("pairs", "pairs")):
            records = trial["ranking"][lane]
            self.assertEqual(344, len(records))
            for record in records:
                self.assertIn(record["page"], record["pages"])
                self.assertTrue(all(1 <= r <= len(record["pages"]) for r in record["ranks"].values()))
            for key, results in summary["reader_scores"][scores].items():
                self.assertEqual(results["top1"], sum(v["ranks"][key] == 1 for v in records))
