"""Edition identity, physical evidence, retrieval and negative feedback."""

import gzip
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.census_estimate_editions import edition_relation, matches_edition_passage
from au_ree_v3.contracts import ResourceScope
from au_ree_v3.observations import digest as statement_hash
from au_ree_v3.resource_context import edition_statement_id
from research.census_recovery import announcement_registry as registry
from research.census_recovery import binding_review as review
from research.census_recovery import estimate_links as links
from research.census_recovery import evidence_links as evidence
from research.census_recovery import resource_feedback as feedback
from research.census_recovery.statement_review import aligned_mass_unit


class EstimateRelationTests(unittest.TestCase):
    def setUp(self):
        self.first = dict(
            sha256="1" * 64,
            published="2021-05-07",
            primary=True,
            project="p",
            scope="all",
            eligible=True,
            effective="2021-04-01",
            class_partition=["Inferred"],
            cutoff=("1", "%", "TREO"),
            material="ore",
            denominator="dry",
            chemistry="TREO",
            values=[["10", "2.1"]],
        )
        self.second = dict(
            self.first, sha256="2" * 64, primary=False, published="2023-01-01", effective=None
        )

    def relation(self, **kwargs):
        return edition_relation(self.first, dict(self.second, **kwargs), direct_reference=True)

    def test_edition_identity_is_source_local(self):
        scope = ResourceScope(scope_id="s", project_id="p", name="all")
        self.assertEqual(
            edition_statement_id(scope, "1", None, "2021-05-07"),
            statement_hash(["fresh-resource-statement-v1", "s", "1", None, "2021-05-07"]),
        )
        self.assertNotEqual(
            edition_statement_id(scope, "1", None, None), edition_statement_id(scope, "2", None, None)
        )
        self.assertEqual(self.relation(), "restatement")
        self.assertEqual(edition_relation(self.first, self.second), "insufficient")
        self.assertEqual(self.relation(sha256=self.first["sha256"]), "unrelated")
        self.assertEqual(self.relation(project="q"), "unrelated")
        self.assertEqual(self.relation(scope="north"), "different scope")

    def test_time_eligibility_and_update(self):
        self.assertEqual(self.relation(eligible=False), "insufficient")
        self.assertEqual(self.relation(effective="2021-02-30"), "insufficient")
        self.assertEqual(self.relation(published="2021-05-07"), "insufficient")
        self.assertEqual(self.relation(effective="2022-01-01", primary=True), "update")
        self.assertEqual(self.relation(effective="2022-01-01"), "conflict")
        self.first.update(effective=None)
        self.assertEqual(self.relation(), "insufficient")
        self.first["approved_upper_bound"] = self.first["published"]
        self.assertEqual(self.relation(), "restatement")
        self.first["primary"] = False
        self.assertEqual(self.relation(), "insufficient")

    def test_material_cutoff_and_class_partitions_are_not_transferable(self):
        for k, val in dict(
            chemistry="TREO-CeO2",
            material="concentrate",
            denominator="wet",
            cutoff=("2", "%", "TREO"),
            class_partition=["Measured", "Indicated"],
        ).items():
            with self.subTest(k=k):
                self.assertEqual(self.relation(**{k: val}), "incompatible basis")
                self.assertEqual(self.relation(**{k: None}), "insufficient")
        self.assertEqual(self.relation(values=[["10", "2.2"]]), "conflict")

    def test_column_locators_cannot_fall_back_to_page_match(self):
        view = SimpleNamespace(
            document=lambda _: SimpleNamespace(pages=["one  two"]), witness=lambda *a: True
        )
        for loc in ("PDF page 2, lines 1-1, column 5", "PDF page 1, lines 1-3, column 5"):
            anchor = dict(locator=loc, sha256="h", page=1, quote="two")
            self.assertFalse(matches_edition_passage(view, anchor))


class RetrievalTests(unittest.TestCase):
    def test_tonnage_header_is_bound_to_its_own_column(self):
        row = dict(page=1, caption=1)
        cell = dict(
            unit="t", role="ore_mt", unit_label=dict(line=4, start_column=8, end_column=13, text="Tonnes")
        )

        def check(first, second=""):
            return aligned_mass_unit(["title", first, second, "       Tonnes"], row, cell)

        unit, proof = check("       Million")
        self.assertEqual((unit, proof["labels"]), ("Mt", ["Million", "Tonnes"]))
        self.assertEqual(check("                   Million"), ("t", None))
        self.assertEqual(check("       Million", "       Million"), (None, None))
        self.assertEqual(check("       Million", "       grade"), (None, None))

    def test_scope_is_not_inherited_from_the_company(self):
        projects = {
            i: SimpleNamespace(name=n, listing_code=t)
            for i, n, t in (("p", "XX150 — East", "AAA"), ("q", "Grass", "BBB"), ("r", "West", "AAA"))
        }
        patterns = {i: re.compile(p.name) for i, p in projects.items()}
        search = registry.search_aliases(projects, patterns)
        self.assertTrue(search["p"].search("XX150 reserves"))
        self.assertFalse(patterns["p"].search("XX150 reserves"))
        self.assertEqual(
            registry.documentary_subjects("Grass and West", patterns, {"p"}, projects),
            {"q": "other issuer", "r": "same issuer"},
        )
        self.assertEqual(
            links.classify_window({"estimate", "chemical"}, "registered", 2), "multiple projects"
        )
        projects["q"].name = "XX150 — West"
        self.assertFalse(registry.search_aliases(projects, patterns)["p"].search("XX150 reserves"))

    def test_reject_neighbouring_sentences_and_fiscal_dates(self):
        mentions = evidence.dated_mentions(
            ["ASX announcement 10 May 2022. Alpha mineral resource statement."]
        )
        self.assertNotIn("Alpha", mentions["2022-05-10"]["clause"])
        period = evidence.dated_mentions(["ASX resources report for year ended 30 June 2021"])
        self.assertTrue(evidence.financial_period(period["2021-06-30"]))
        title = (
            "¹ Details released to ASX: 5 May 2021 (Gold) ² Details released to ASX: 7 June 2022 (Alpha MRE)"
        )
        self.assertNotIn("Gold", evidence.dated_mentions([title])["2022-06-07"]["clause"])
        multiple = dict(quote="Alpha MRE announced 1 June 2021 and 2 June 2021")
        self.assertEqual(
            links.target_reason(multiple, {}, "p", {"p": re.compile("Alpha")}), "multiple dates in passage"
        )

    def test_trials_and_vesting_are_not_resource_statements(self):
        for title in ("TREO mineral resource vesting condition", "measured 3 Mt TREO metallurgical sample"):
            self.assertEqual(
                links.classify_window(feedback.context_markers(title), "registered", 1), "non resource"
            )
        self.assertEqual(
            links.classify_window(feedback.context_markers("Inferred 4 Mt 2% TREO"), "registered", 1),
            "scope and REE lead",
        )

    def test_keep_only_the_matching_project_and_prior_date(self):
        index = {"a": dict(aliases={"p": [3], "q": [4]}), "b": dict(aliases={"p": [2]})}
        records = {h: dict(clock=dict(day=day, conflict=False)) for h, day in (("a", "2023"), ("b", "2022"))}

        def reason(page):
            return links.local_filter(
                ("p", "a", "b"), dict(page=page), index, {"a": {"p"}, "b": {"p"}}, records, {"p"}
            )

        self.assertIsNone(reason(3))
        self.assertEqual(reason(4), "another local project")
        records["b"]["clock"]["day"] = "2024"
        self.assertEqual(reason(3), "no prior publication")

    def test_new_source_changes_only_dependent_scope_checks(self):
        index = {"a": dict(pages=2, aliases={"p": [1]})}
        records = {"a": dict(checkpoint="1"), "b": dict(checkpoint="2")}

        def key(pid, rule="v1"):
            case = dict(project_id=pid, gate="open", scope_search=dict(cases=[]))
            return feedback.scope_inputs(
                case, index, records, {"a": {"p"}, "b": {"q"}}, {}, "aliases", "reader", "2023", rule
            )

        old = key("p"), key("q")
        index["b"] = dict(pages=5, aliases={"q": [4]})
        self.assertEqual(key("p"), old[0])
        self.assertNotEqual(key("q"), old[1])
        self.assertNotEqual(key("p", "v2"), old[0])

    def test_lookup_is_idempotent_and_isolated(self):
        edge = links.relationship("p", "report", "origin", "restatement", dict(page=3), estimate="e")
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        review.index_estimate_links(db, [edge, edge])
        self.assertEqual(review.estimate_history(db, project="p", estimate="e", source="origin"), [edge])
        self.assertEqual(review.estimate_history(db, source="report", project="q"), [])
        self.assertEqual(db.execute("SELECT count(*) FROM main.sqlite_schema").fetchone()[0], 0)
        db.execute("CREATE TEMP TABLE other_work (v TEXT)")
        db.execute("INSERT INTO other_work VALUES ('pending')")
        second = links.relationship("q", "other", "file", "retrieval only", dict(page=1))
        with self.assertRaises(ValueError):
            review.index_estimate_links(db, [second, dict(second, projection_allowed=True)])
        self.assertEqual(review.estimate_history(db), [edge])
        self.assertTrue(db.in_transaction)
        for patch in (dict(project="q"), dict(anchor={}), dict(projection_allowed=True)):
            with self.assertRaises(ValueError):
                review.index_estimate_links(db, [dict(edge, **patch)])
        with TemporaryDirectory() as work:
            path = Path(work) / "proof.gz"
            raw = gzip.compress(as_json(dict(schema=links.RULE, links=[edge], projection_allowed=False)))
            path.write_bytes(raw)
            self.assertEqual(links.lookup(path, digest(raw), estimate="e"), [edge])
            with self.assertRaises(ValueError):
                links.lookup(path, "wrong", project="p")


class SealedEvidenceTests(unittest.TestCase):
    def test_pinned_cohort_and_original_class_anchors(self):
        import json

        docs = Path(__file__).resolve().parents[1] / "docs/research"
        receipt = docs / "round_summary_r361.json"
        raw = receipt.read_bytes()
        record = json.loads(raw)["evidence"]
        cases = {x["project"]: x["prior"] for x in record["cohort"]}
        self.assertEqual(len(cases), 48)
        for round_id in ("359", "360"):
            _, frozen = links.frozen_scope(docs / f"round_summary_r{round_id}.json")
            expected = {x["project_id"]: x["gate"] for x in frozen["cells"] if x["column_id"] == "mre_scope"}
            self.assertEqual(cases, expected)
        self.assertEqual(record["evaluation"]["after"]["top_one"], 8)
        self.assertFalse(any(x["projection_allowed"] for x in record["links"]))
        (pair,) = [x for x in record["links"] if x["link"]["relation"] == "restatement"]
        self.assertTrue(pair["original"].startswith("4cfc91f4"))
        self.assertTrue(pair["report"].startswith("5f72a088"))
        self.assertEqual(pair["anchor"]["recalculation"]["mass_kt"], "974")
        negatives = [x for x in record["links"] if x["link"]["relation"] == "incompatible classification"]
        self.assertEqual((len(negatives), len({x["original"] for x in negatives})), (6, 3))
        self.assertTrue(all(x["estimate"] is None for x in negatives))
        same_file = links.lookup(receipt, digest(raw), source=negatives[0]["report"])
        panels = {x["project"]: x["anchor"] for x in same_file if x["link"]["relation"] == "named panel"}
        for project, line in (("AU-2a3a86a4d971e9f9838d", 47), ("AU-908fd6f4461622e89548", 28)):
            self.assertIn(f"PDF page 14, line {line}", panels[project]["locator"])
        self.assertEqual(
            sum(x["references"] for x in record["cohort"]), len(record["target_review"]["checked"])
        )


class DocumentUnderstandingTests(unittest.TestCase):
    def test_caption_and_number_roles(self):
        from research.census_recovery.statement_review import local_caption

        self.assertEqual(local_caption([], dict(title="Area 2Mineral Resource")), "Area 2 Mineral Resource")
        lines = ["Table 3", "East mineral resource", "Total"]
        self.assertEqual(
            local_caption(lines, dict(title="Table 3", caption=1, line=3)), "Table 3 East mineral resource"
        )
        self.assertEqual(local_caption(lines, dict(title="Table 3", caption=1, line=2)), "Table 3")
        self.assertEqual(feedback.percentage_role("12% increase in ore at a 1% cut-off", 1, 2), "change")
        self.assertEqual(feedback.percentage_role("1% TREO cut-off", 1, 1), "cutoff")
        self.assertTrue(feedback.printed_class_conflict("M+Ind+Inf 10.1", "MEASURED_INDICATED_TOTAL"))
        self.assertFalse(
            feedback.printed_class_conflict("M+Ind+Inf 10.1", "MEASURED_INDICATED_INFERRED_TOTAL")
        )

    def test_citations_must_agree_with_original_deposit_and_date(self):
        src = ["ASX Announcement\n16 May 2022\nEast Mineral Resource Estimate"]
        statement = 'ASX announcement 16 May 2022, "East Mineral Resource Estimate"'

        def link(msg):
            return evidence.titled_citation(src, 1, msg, re.compile("East"), "2022-05-16")

        self.assertFalse(link(statement)["transfer_allowed"])
        self.assertIsNone(link(statement.replace("May", "June")))
        self.assertIsNone(link(statement.replace("East", "West")))
        self.assertIsNone(link(statement + " " + statement))

    def test_score_requires_one_prediction_per_question_and_keeps_abstentions(self):
        from research.census_recovery import document_benchmark as bench

        qs = [
            dict(id="x", kind="pair", group="g", partition="development", sha256="h"),
            dict(id="y", kind="pair", group="g", partition="development", sha256="j"),
        ]
        gold = {"x": dict(expected=dict(edition="same")), "y": dict(expected=dict(edition="insufficient"))}
        pred = dict(
            schema=bench.VERSION,
            questions=digest(as_json(qs)),
            outputs={"x": {"answer": {}}, "y": {"answer": {"edition": "insufficient"}}},
        )
        tally = bench.score(qs, pred, gold)["scores"]["all.edition"]
        self.assertEqual((tally["n"], tally["correct"], tally["unanswered"], tally["fn"]), (2, 1, 1, 1))
        self.assertIsNone(tally["precision"])
        qs[1]["partition"] = "holdout"
        pred["questions"] = digest(as_json(qs))
        with self.assertRaises(ValueError):
            bench.score(qs, pred, gold)
        del pred["outputs"]["x"]
        with self.assertRaises(ValueError):
            bench.score(qs, pred, gold)
