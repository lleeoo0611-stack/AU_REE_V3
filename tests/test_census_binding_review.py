"""Exercise candidate evidence without bootstrapping a private research workspace."""

from contextlib import closing
import re
import sqlite3
from types import SimpleNamespace
import unittest

from au_ree_v3.resource_statement_qualifiers import measurement_role
from research.census_recovery.binding_review import (
    compare_reported, matches_statement, named_subject, redirect, scope_relation, semantic_keys, sqlite_review,
)
from research.census_recovery.evidence_links import compare_value
from research.census_recovery.materialize import attach_comparisons


class BindingReviewTest(unittest.TestCase):
    def test_deduplicate_spans_without_deduplicating_project_decisions(self):
        raw = dict(sha256="a" * 64, page=3, line=4, locator="PDF page 3, line 4",
                   quote="Inferred 23 Mt", lane="table", ref="r")
        with closing(sqlite3.connect(":memory:")) as db:
            sqlite_review(db, [dict(raw, project=p, id=p) for p in ("first", "second")])
            self.assertEqual([(3,)], db.execute(
                "SELECT page FROM spans JOIN spans_fts ON spans.rowid=spans_fts.rowid "
                "WHERE spans_fts MATCH 'inferred'").fetchall())
            self.assertEqual(2, db.execute("SELECT count(*) FROM bindings").fetchone()[0])
            self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE name='selections'").fetchall())
        with closing(sqlite3.connect(":memory:")) as db:
            with self.assertRaises(ValueError):
                sqlite_review(db, [dict(raw, project="first", id="bad", sha256="fake")])

    def test_longer_name_is_a_hint_and_cannot_transfer_the_value(self):
        patterns = dict(a=re.compile("Hill"), b=re.compile("Hill Creek"), c=re.compile("Gully"))
        self.assertEqual(["b"], named_subject("Hill Creek Mineral Resources", patterns))
        self.assertEqual(["a", "b", "c"], named_subject("Hill, Hill Creek and Gully", patterns))
        data = dict(lane="table", sha256="h", subjects=["b"], keys=dict(row="printed"))
        first, second = dict(data, project="a", id="A"), dict(data, project="b", id="B")
        redirect([first], {"b": {}})
        self.assertFalse(first["reroute"]["qualified"])
        self.assertIsNone(first["reroute"]["target_binding"])
        redirect([first, second], {"b": {"h": {}}})
        self.assertEqual("B", first["reroute"]["target_binding"])
        self.assertFalse(first["reroute"]["transfer_allowed"])
        with self.assertRaises(ValueError):
            redirect([first], {"b": {"h": {}}})

    def test_estimate_class_and_position_are_distinct(self):
        obj = SimpleNamespace(physical_page=1, caption_line=3, row_line=5)
        check = dict(scope="Central", cutoff=dict(amount="500", unit="ppm", analyte="TREO"),
                     material=dict(basis="WHOLE_ORE"), category="INFERRED_ONLY",
                     roles=dict(ESTIMATE_EFFECTIVE_DATE=dict(status="BOUND", value=dict(date="2026-04-01"))))
        def keys(sha="a", **kw):
            return semantic_keys("owner", sha, obj, {**check, **kw})
        original = keys()
        self.assertTrue(original["estimate"])
        obj.row_line += 1
        self.assertNotEqual(original["row"], keys()["row"])
        self.assertEqual(original["estimate"], keys("b")["estimate"])
        self.assertNotEqual(original["panel"], keys("b")["panel"])
        self.assertNotEqual(original["partition"], keys(category="TOTAL")["partition"])
        self.assertNotEqual(original["estimate"], keys(scope="South")["estimate"])
        self.assertNotEqual(original["estimate"], keys(cutoff=dict(check["cutoff"], amount="300"))["estimate"])
        for k in ("scope", "material", "cutoff", "roles"):
            self.assertIsNone(keys(**{k: {}})["estimate"])

    def test_missing_or_conflicting_context_never_proves_identity(self):
        evidence = dict(sha256="a", page=7)
        parent = dict(value="North", statement_id="s", statement_date="2025", evidence=evidence)
        v = dict(scope="North", statement_id="", evidence=evidence)
        self.assertTrue(matches_statement(v, parent, str.lower))
        self.assertFalse(matches_statement(dict(v, statement_date="2026"), parent, str.lower))
        for k, different in (("sha256", "b"), ("page", 9)):
            self.assertFalse(matches_statement(dict(v, evidence={**evidence, k: different}), parent, str.lower))
        self.assertEqual("same page", scope_relation("b", 7, [parent, dict(parent, evidence=dict(evidence, sha256="b"))]))
        self.assertEqual("other page", scope_relation("a", 8, [parent]))
        self.assertEqual("other edition", scope_relation("b", 7, [parent]))
        self.assertEqual("no selection", scope_relation("b", 7, []))
        parent["evidence"] = dict(evidence, metadata=dict(cutoff="200 ppm"))
        v["evidence"] = dict(evidence, metadata=dict(cutoff="300 ppm"))
        self.assertFalse(matches_statement(dict(v, statement_id="s"), parent, str.lower))

    def test_precise_first_failed_measurement_requirement(self):
        def role(**kw):
            default = dict(header=True, raw_rounding_interval=["2", "3"], variable="grade",
                           unit="ppm", chemical_basis="TREO", unit_label=True)
            return measurement_role(SimpleNamespace(**{**default, **kw}), "inf", None)
        self.assertEqual(("inf_treo_grade", None), role())
        self.assertEqual("COLUMN_ROLE", role(header=None, unit=None)[1])
        self.assertEqual("QUANTITY_INVALID", role(raw_rounding_interval=None)[1])
        self.assertEqual("CHEMICAL_BASIS_MISMATCH", role(chemical_basis="TREO-CeO2")[1])
        self.assertEqual("MATERIAL_BASIS_UNBOUND", role(variable="ceo2_ppm", unit="%", chemical_basis="CeO2")[1])
        self.assertEqual("UNIT_UNBOUND", role(variable="ore_mt", unit="t", unit_label=None)[1])

    def test_direct_quote_cannot_compare_to_itself_instead_of_calculation(self):
        proof = dict(sha256="a", metadata=dict(calculated_kt="56.5", rounding_interval=["56.1", "57.0"],
                                              formula="ore times grade", formula_sha256="formula"))
        calc = dict(value="55.4", unit="kt", evidence=proof, statement_id="s", category="indicated")
        reported = dict(calc, origin="AS_REPORTED_RESOURCE", raw_value="55,400", raw_unit="t")
        self.assertEqual("DIFFERENT_KEEP_REPORTED", compare_value(calc, [reported])["result"])
        card = compare_reported(calc, [reported], {"ore": []})
        self.assertFalse(card["overlaps"])
        self.assertEqual("56.5", card["calculated"])
        self.assertIsNone(compare_reported(calc, [dict(reported, statement_id="x")], {}))
        cells = dict(quantity=dict(entries=[reported]), ore=dict(entries=[]))
        doc = dict(projects=[dict(project_id="p", cells=cells)])
        attach_comparisons(doc, {"p": {"quantity": card}})
        self.assertEqual("55.4", cells["quantity"]["entries"][0]["value"])
        cells["ore"]["entries"].append("substituted")
        with self.assertRaises(ValueError):
            attach_comparisons(doc, {"p": {"quantity": card}})
