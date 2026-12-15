"""Experimental formula discovery never grants comparability or bypasses identity checks."""
from decimal import Decimal
import unittest

from au_ree_v3 import material_flow as flow
from au_ree_v3.flow_expansion import expand
from au_ree_v3.research_graph import anchor, edge, fact, node
from au_ree_v3.store import Store


class ExpansionTests(unittest.TestCase):
    def setUp(self):
        store = self.enterContext(Store(":memory:"))
        self.enterContext(store.transaction())
        self.db = store.connection
        node(self.db, "p", "Project")
        node(self.db, "s", "ResourceStatement")

    def add(self, role, value, unit, species=None, sha="e"*64, **overrides):
        a = anchor(self.db, sha, 2, "table 1", f"{species} {value} {unit}")
        attrs = dict(statement_id="s", category="Total", scope="first zone", cutoff="100 ppm",
                     material="WHOLE_ORE", effective_date="2024-05-12", species=species)
        return fact(self.db, "p", role, value, anchor_id=a, unit=unit, **(attrs | overrides))

    def output(self, role):
        return self.db.execute("""SELECT f.value,r.low,r.high,f.status FROM flow_result r
            JOIN fact f ON f.id=r.fact_id JOIN active_flow USING(fact_id)
            WHERE r.formula_id=? ORDER BY f.id""", (role,)).fetchall()

    def test_chain_intervals_rerun_and_invalidation(self):
        ore = self.add("ore_mass", "2.00", "Mt")
        self.add("treo_grade", "1.0", "kg/t", "TREO", metadata={"members":flow.MAGNET})
        for species in flow.MAGNET:
            self.add("oxide_grade", "50", "ppm", species)
        before = expand(self.db)
        self.assertEqual(before, expand(self.db))
        self.assertEqual(before["outputs"]["oxide_mass"], 4)
        self.assertEqual(before["outputs"]["Nd_to_Nd2O3"], 0)
        [(share, low, high, status)] = self.output("magnet_share")
        self.assertEqual((share, status), ("20", "experimental"))
        self.assertLess(Decimal(low), Decimal(share))
        self.assertGreater(Decimal(high), Decimal(share))
        revision = self.add("ore_mass", "3.00", "Mt")
        expand(self.db)
        self.assertEqual(self.output("contained_treo"), [])
        edge(self.db, revision, "SUPERSEDES", ore, rule="revision",
             anchor_id=flow.lookup(self.db, revision)["anchor_id"], status="verified", eligible=True)
        expand(self.db)
        self.assertEqual(self.output("contained_treo")[0][0], "3")
        self.assertEqual(self.db.execute("SELECT count(*) FROM flow_result WHERE formula_id='contained_treo'").fetchone()[0], 2)
        self.assertFalse(self.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_citation_is_not_an_estimate_link(self):
        self.add("ore_mass", "50", "Mt")
        self.add("grade", "1000", "ppm", "TREO", sha="c"*64)
        edge(self.db, "e"*64, "REFERENCES", "c"*64, rule="citation")
        expand(self.db)
        [(possible, reason)] = self.db.execute("SELECT eligible,reason FROM flow_applicability WHERE formula_id='contained_treo'")
        self.assertEqual((possible, reason), (0, "no approved same-estimate relation"))

    def test_proportion_uses_named_denominator(self):
        self.add("contained_treo", "1.2", "kt", "TREO", metadata={"members":flow.MAGNET})
        self.add("ndpr_share", "26.4", "% of TREO", "Nd2O3+Pr6O11", material="TREO")
        self.add("dytb_share", "2.8", "%", "Dy2O3+Tb4O7", material="concentrate")
        self.add("magnet_grade", "99", "ppm", "HREE")
        self.add("ore_mass", "10", "Mt")
        expand(self.db)
        self.assertEqual(self.output("ndpr_from_share")[0][0], "0.3168")
        self.assertEqual(self.output("dytb_from_share"), [])
        self.assertEqual(self.output("magnet_from_grade"), [])

    def test_zero_role_duplicates_and_conflicting_mass(self):
        self.add("ore_mass", "1.2", "Mt")
        self.add("treo_grade", "1.00", "%", "TREO")
        self.add("contained_treo", "900", "kt", "TREO")
        self.add("oxide_grade", "23", "ppm", "Dy2O3", category="Measured")
        self.add("oxide_grade", "23", "ppm", "Tb4O7", material="concentrate")
        expand(self.db)
        self.assertFalse(self.output("contained_treo"))
        self.assertFalse(self.output("oxide_mass"))
        self.assertFalse(self.output("dytb"))
        self.assertEqual(self.output("reo_per_tonne")[0][0], "10")

    def test_named_material_association_requires_both_pages(self):
        from au_ree_v3.mineral_assemblage import composition_rows
        previous = ("For Hillside the ratio of monazite to xenotime is 3:1 based on 5 composite samples. "
                    "The ratio of rare earth elements contained in the rare earth bearing minerals "
                    "monazite and xenotime is presented in Table 11 below.")
        header = ("Table 11: Ratio of rare earth oxide elements contained in the monazite and xenotime.\n"
                  "Rare earth oxide  Oxide %\n")
        page = header + "Dysprosium (Dy2O3) 21.0\nPraseodymium\n79.0\n(Pr6O11)\nTotal 100%\n"
        scope = "Table 6: Hillside Mineral Resource Estimate"
        rows = composition_rows(previous, page, scope)
        self.assertEqual([x[:2] for x in rows], [("Dy2O3", "21.0"), ("Pr6O11", "79.0")])
        for bad in (page.replace("79.0", "69.0"), page.replace("Table 11", "Table 12"),
                    page.replace("Dy2O3", "HREE"), page.replace("Pr6O11", "Dy2O3")):
            self.assertFalse(composition_rows(previous, bad, scope))
        self.assertFalse(composition_rows(previous, page, scope.replace("Hillside", "Other")))
