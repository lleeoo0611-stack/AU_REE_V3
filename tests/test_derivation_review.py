from copy import deepcopy
from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_standard import cell, entry
from au_ree_v3.contracts.temporal import evaluate_temporal, TemporalEvidence
from research.census_recovery.derivation_review import dependencies, masked_replay, review_gaps


class DerivationTests(unittest.TestCase):
    def setUp(self):
        self.sha = "c" * 64
        self.cutoff = "2026-12-15"
        self.text = "Inferred 4.0 Mt @ 1,125 ppm TREO"
        self.view = SimpleNamespace(pages=lambda _: [self.text])
        td = evaluate_temporal(
            source_sha256=self.sha, cutoff=self.cutoff, observation_role="DOCUMENT",
            publication_date=self.cutoff, evidence=[TemporalEvidence(
                self.sha, "PUBLISHER_EDITION_RECORD", self.cutoff, "index", "a" * 64)])
        self.edition = dict(project_ids=["p"], sha256=self.sha, temporal_decision=td.to_dict(),
                            receipt_sha256="a" * 64, integrity="EXACT_SHA")
        self.ore = self.item("4.0", "Mt", "ORE")
        self.grade = self.item("1,125", "ppm", "TREO")
        self.cells = dict(inf_ore_mt=cell([self.ore]), inf_treo_grade=cell(), inf_treo_kt=cell())
        self.board = dict(projects=[dict(project_id="p", cells=self.cells)], cutoff=self.cutoff, candidate_id="c")
        self.routes = dict(candidate="c", cells=[dict(project_id="p", column_id=f, added=False,
                           reason="awaiting input", gate="missing prerequisite" if f == "inf_treo_kt" else "page cue without bound value") for f in ("inf_treo_kt", "inf_treo_grade")])

    def item(self, value, unit, basis):
        proof = dict(sha256=self.sha, page=1, locator="line 1", quote=self.text, metadata={"cutoff": "500 ppm"})
        return entry(value, "AS_REPORTED_RESOURCE", proof, raw_unit=unit, unit=unit, basis=basis,
                     statement_id="s", material="WHOLE_ORE", scope="ore", category="INFERRED_ONLY")

    def calc(self, grade=None):
        return review_gaps(self.board, self.routes, [self.edition], self.view,
                           [dict(project_id="p", column_id="inf_treo_grade", entry=grade or self.grade)])

    def test_overlay_replays_without_workspace_or_mutation(self):
        before = deepcopy(self.board)
        a = review_gaps(self.board, self.routes, [self.edition], self.view)
        self.assertEqual(a["rows"][0]["missing"], ["inf_treo_grade"])
        self.assertFalse(a["additions"])
        run = self.calc()
        self.assertEqual(run, self.calc())
        result = run["additions"][0]["entry"]
        self.assertEqual(result["value"], "4.5000")
        self.assertEqual(result["origin"], "DISPLAY_DERIVATION")
        self.assertEqual(len(result["input_ids"]), 2)
        self.assertEqual(len(result["evidence"]["metadata"]["rounding_interval"]), 2)
        self.assertEqual(before, self.board)

    def test_conflict_or_incompatible_input_cannot_backfill(self):
        for changed in ({"material": "CONCENTRATE"}, {"statement_id": "next"}, {"category": "TOTAL"},
                        {"basis": "TREO-CeO2"}, {"badges": ["OCR_UNCHECKED"]}):
            with self.subTest(changed=changed):
                self.assertFalse(self.calc({**self.grade, **changed})["additions"])
        self.routes["cells"][0]["gate"] = "statement or value conflict"
        self.assertFalse(self.calc()["additions"])

    def test_excluded_from_calculation_even_with_complete_columns(self):
        grade = deepcopy(self.grade)
        grade["evidence"].setdefault("metadata", {})["derivation_eligible"] = False
        self.assertFalse(self.calc(grade)["additions"])

    def test_bound_board_clock_and_sha(self):
        self.board["cutoff"] = "2026-12-14"
        self.assertFalse(self.calc()["additions"])
        self.board["cutoff"] = self.cutoff
        self.edition["temporal_decision"]["source_sha256"] = "b" * 64
        self.assertFalse(self.calc()["additions"])
        self.routes["candidate"] = "wrong"
        with self.assertRaises(ValueError):
            self.calc()

    def test_plan_is_not_a_formula_and_count_does_not_impute_zero(self):
        self.cells.update(latest_study=cell(), product=cell(), elements_reported=cell(), el_dy2o3=cell())
        self.routes["cells"] = [dict(self.routes["cells"][0], column_id=f) for f in ("elements_reported", "product")]
        audit = review_gaps(self.board, self.routes, [], self.view)
        self.assertEqual(audit["metrics"]["formula_gaps"], 1)
        self.assertEqual(audit["metrics"]["outcomes"], {"plan evidence": 1, "absent inputs": 1})
        self.assertFalse(audit["additions"])
        self.assertEqual(list(dependencies(("ndpr", "magnet_reo", "hree_dytb"), {
            "ndpr": cell(), "magnet_reo": cell(), "hree_dytb": cell()})),
            ["magnet_reo", "ndpr", "hree_dytb"])

    def test_linked_residual_requires_the_original_definition_and_independent_share(self):
        self.text = "Inferred 720 680 2,300"
        formula = "MREO (Nd2O3 + Pr6O11 + Tb4O7 + Dy2O3)"
        document = SimpleNamespace(pages=[self.text + "\n" + formula + " is ~94% NdPr."])
        self.view.document = lambda _: document
        self.view.witness = lambda h, pg, text: text in document.pages[pg - 1]
        magnet = self.item("720", "ppm", "PrNdDyTb_REO")
        magnet["evidence"]["metadata"]["group_definition"] = dict(
            quote=formula, members=["Nd2O3", "Pr6O11", "Tb4O7", "Dy2O3"])
        ndpr = self.item("680", "ppm", "Nd2O3+Pr6O11")
        ndpr["evidence"]["metadata"]["group_definition"] = dict(quote="Nd2O3 + Pr6O11", page=1)
        self.cells.update(el_nd2o3=cell(), el_pr6o11=cell(), el_tb4o7=cell(), el_dy2o3=cell(),
                          ndpr=cell([ndpr]), magnet_reo=cell([magnet]), hree_dytb=cell(),
                          inf_treo_grade=cell([self.item("2,300", "ppm", "TREO")]))
        self.routes["cells"] = [dict(self.routes["cells"][0], column_id="hree_dytb")]
        args = self.board, self.routes, [self.edition], self.view
        self.assertFalse(review_gaps(*args, use_controls=False)["additions"])
        value, = review_gaps(*args)["additions"]
        self.assertEqual(value["entry"]["value"], "40")
        self.cells["hree_dytb"] = cell([value["entry"]])
        scores = masked_replay(self.board, [self.edition], self.view)["scores"]
        self.assertEqual(scores["operand_only"], {"abstained": 1})
        self.assertEqual(scores["linked_controls"], {"matched": 1})
        self.cells["hree_dytb"] = cell()
        document.pages[0] = document.pages[0].replace("94%", "83%")
        self.assertFalse(review_gaps(*args)["additions"])

    def test_no_replacement_or_claim_of_formal_selection(self):
        with self.assertRaises(ValueError):
            self.calc(dict(self.grade, badges=["VERIFIED"]))
        self.cells["inf_treo_kt"] = cell(status="NOT_APPLICABLE")
        with self.assertRaises(ValueError):
            self.calc()

    def test_changed_input_rechecks_existing_target_without_replacement(self):
        self.cells["inf_treo_kt"] = cell([self.item("9.00", "kt", "TREO")])
        self.routes["cells"] = self.routes["cells"][1:]
        run = self.calc()
        self.assertEqual(run["additions"], [])
        retained, = run["retained"]
        self.assertEqual(retained["changed"], ["inf_treo_grade"])
        self.assertEqual(retained["comparison"][0]["result"], "DIFFERENT_KEEP_REPORTED")
        self.assertEqual(self.cells["inf_treo_kt"]["entries"][0]["value"], "9.00")
