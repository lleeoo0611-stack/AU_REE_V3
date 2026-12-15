"""End-to-end checks for computations in the SQLite Store."""
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from au_ree_v3.material_flow import MAGNET, calculate, lookup, masked_replay, missing_inputs
from au_ree_v3.research_graph import anchor, fact, node
from au_ree_v3.store import Store


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.storage = TemporaryDirectory()
        self.addCleanup(self.storage.cleanup)
        self.path = Path(self.storage.name) / "research.sqlite"
        self.store = self.enterContext(Store(self.path))
        self.db = self.store.connection
        with self.store.transaction():
            node(self.db, "p", "Project")
            node(self.db, "s", "ResourceStatement")

    def observation(self, role, value, unit, species=None, material="WHOLE_ORE", **kwargs):
        props = dict(statement_id="s", scope="deposit-1", cutoff="500 ppm", category="Inferred",
                     material=material, species=species, unit=unit, effective_date="2026-01-01")
        props.update(kwargs)
        sha = props.pop("sha", "a" * 64)
        proof = props.pop("proof", {})
        witness = anchor(self.db, sha, 3, "table A", f"Inferred {role}: {value} {unit}", proof)
        return fact(self.db, "p", role, value, anchor_id=witness, **props)

    def test_partition_graph_reopens_and_keeps_interval(self):
        with self.store.transaction():
            ore = self.observation("ore_mass", "2.00", "Mt")
            hm = self.observation("hm_grade", "4.00", "%", "HM")
            carrier = self.observation("mineral_fraction", "5.0", "%", "monazite", "HEAVY_MINERAL")
            inputs = [ore, hm, carrier]
            self.assertEqual(missing_inputs(self.db, "mineral_treo", inputs), ["mineral_treo_grade"])
            self.assertEqual(calculate(self.db, "mineral_treo", inputs)["missing"], ["mineral_treo_grade"])
            wrong = self.observation("mineral_treo_grade", "40.0", "%", "TREO", "xenotime")
            with self.assertRaises(ValueError):
                calculate(self.db, "mineral_treo", [*inputs, wrong])
            inputs.append(self.observation("mineral_treo_grade", "40.0", "%", "TREO", "monazite"))
            result = calculate(self.db, "mineral_treo", inputs)
            self.assertEqual(result, calculate(self.db, "mineral_treo", inputs))
            self.assertEqual(result["value"], "1.6")
            self.assertLess(Decimal(result["low"]), Decimal("1.6"))
            self.assertGreater(Decimal(result["high"]), Decimal("1.6"))
        with Store(self.path) as reopened:
            db = reopened.connection
            self.assertEqual(lookup(db, result["fact_id"])["status"], "experimental")
            self.assertEqual([f[0] for f in db.execute("SELECT input_id FROM flow_input ORDER BY ordinal")], inputs)
            self.assertEqual(db.execute("SELECT count(*) FROM graph_edge WHERE relation='DERIVED_FROM'").fetchone(), (4,))
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def test_treo_guards_and_rollback(self):
        with self.assertRaisesRegex(RuntimeError, "interrupt"):
            with self.store.transaction():
                ore = self.observation("ore_mass", "20", "Mt")
                grade = self.observation("treo_grade", "300", "ppm", "TREO")
                self.assertEqual(calculate(self.db, "contained_treo", [ore, grade])["value"], "6")
                self.assertEqual(calculate(self.db, "reo_per_tonne", [grade])["value"], "0.3")
                for change in ({"category": "Indicated"}, {"scope": "all"}, {"cutoff": None},
                               {"material": "concentrate"}, {"species": "MREO"}, {"status": "conflict"},
                               {"status": "model"}, {"proof": {"derivation_eligible": False}}):
                    bad = self.observation("treo_grade", "300", "ppm", **({"species": "TREO"} | change))
                    with self.assertRaises(ValueError):
                        calculate(self.db, "contained_treo", [ore, bad])
                raise RuntimeError("interrupt")
        self.assertEqual(self.db.execute("SELECT count(*) FROM flow_result").fetchone(), (0,))

    def test_chemical_sets_and_stoichiometry(self):
        with self.store.transaction():
            nd = self.observation("element_mass", "1.0", "kt", "Nd")
            oxide = calculate(self.db, "Nd_to_Nd2O3", [nd])
            self.assertGreater(Decimal(oxide["value"]), Decimal("1"))
            reverse = calculate(self.db, "Nd2O3_to_Nd", [oxide["fact_id"]])
            self.assertLessEqual(Decimal(reverse["low"]), Decimal("1.0"))
            self.assertGreaterEqual(Decimal(reverse["high"]), Decimal("1.0"))
            hh = [self.observation("oxide_mass", "100.0", "t", s) for s in MAGNET]
            self.assertEqual(calculate(self.db, "ndpr", hh[:2])["value"], "0.2")
            self.assertEqual(calculate(self.db, "dytb", hh[2:])["value"], "0.2")
            self.assertEqual(calculate(self.db, "magnet_reo", hh[:2])["missing"], ["Dy2O3", "Tb4O7"])
            with self.assertRaises(ValueError):
                calculate(self.db, "ndpr", hh[:1]*2)
            magnet = calculate(self.db, "magnet_reo", hh)["fact_id"]
            total = self.observation("contained_treo", "1.0", "kt", "TREO", metadata={"members": MAGNET})
            self.assertEqual(calculate(self.db, "magnet_share", [magnet, total])["value"], "40")

    def test_process_constraints(self):
        with self.store.transaction():
            context = dict(process_id="classifier", endpoint="product", period="year 1", feed_id="mix", mass_basis="dry")
            def add(role, value, unit, species=None):
                return self.observation(role, value, unit, species, metadata=context)
            feed = add("feed", "5", "kt")
            product = add("product_mass", "4", "kt")
            tails = add("tailings", "1", "kt")
            self.assertEqual(calculate(self.db, "balance", [feed, product, tails])["value"], "0")
            bad = add("tailings", "10", "kt")
            with self.assertRaises(ValueError):
                calculate(self.db, "balance", [feed, product, bad])
            recovery = add("recovery", "50", "%", "TREO")
            supplied = add("contained_treo", "1", "kt", "TREO")
            self.assertEqual(calculate(self.db, "recoverable_reo", [supplied, recovery])["value"], "0.5")
            annual = add("annual_feed", "100", "kt/yr")
            grade = add("treo_grade", "2", "%", "TREO")
            self.assertEqual(calculate(self.db, "annual_supply", [annual, grade, recovery])["value"], "1")

    def test_masked_arithmetic_detects_wrong_answer(self):
        with self.store.transaction():
            proof = {"operands": [{"species": "Ore", "value": "1", "unit": "Mt"},
                                  {"species": "TREO", "value": "10", "unit": "ppm"}]}
            self.observation("inf_treo_kt", "42", "kt", proof=proof, origin="DISPLAY_DERIVATION",
                             metadata={"badges": ["CALCULATED"]})
            report = masked_replay(self.db)
            self.assertEqual(report["scores"], {"different value or unit": 1})
            self.assertEqual(report["rows"][0]["computed"], "0.01")

    def test_blind_control_cannot_read_masked_operand_or_merge_statements(self):
        with self.store.transaction():
            self.observation("inf_ore_mt", "2", "Mt")
            node(self.db, "other", "ResourceStatement")
            self.observation("inf_treo_grade", "100", "ppm", statement_id="other", basis="TREO")
            self.observation("inf_treo_kt", "0.20", "kt", origin="DISPLAY_DERIVATION",
                             metadata={"badges": ["CALCULATED"]},
                             proof={"operands": [{"species": "Ore", "unit": "Mt", "value": "2"},
                                                 {"species": "TREO", "unit": "ppm", "value": "100"}]})
            report = masked_replay(self.db)
            self.assertEqual(report["scores"], {"matched": 1})
            self.assertEqual(report["blind_scores"], {"abstained": 1})
            self.observation("inf_treo_grade", "100", "ppm", basis="TREO")
            self.assertEqual(masked_replay(self.db)["blind_scores"], {"matched": 1})

    def test_cross_document_and_reported_precision_controls(self):
        with self.store.transaction():
            ore = self.observation("ore_mass", "10.00", "Mt", precision=["9.8", "10.2"])
            grade = self.observation("treo_grade", "100", "ppm", "TREO", sha="b"*64)
            check = calculate(self.db, "contained_treo", [ore, grade])
            self.assertLess(Decimal(check["low"]), Decimal("0.98"))
            new_ore = self.observation("ore_mass", "10", "Mt", cutoff=None)
            new_grade = self.observation("treo_grade", "99", "ppm", "TREO", cutoff=None, sha="b"*64)
            with self.assertRaisesRegex(ValueError, "cross-document"):
                calculate(self.db, "contained_treo", [new_ore, new_grade])
            with self.assertRaises(ValueError):
                calculate(self.db, "contained_treo", [ore, grade], version="unregistered")

    def test_native_metal_grade_to_mass(self):
        with self.store.transaction():
            ore = self.observation("ore_mt", "1.5", "Mt")
            grade = self.observation("grade", "300", "ppm", "TREO")
            self.assertEqual(calculate(self.db, "contained_treo", [ore, grade])["value"], "0.45")
            oxides = [self.observation(s.lower()+"_ppm", "100", "ppm", s) for s in MAGNET[:2]]
            assigned = [calculate(self.db, "oxide_mass", [ore, x])["fact_id"] for x in oxides]
            self.assertEqual(calculate(self.db, "ndpr", assigned)["value"], "0.3")
            with self.assertRaises(ValueError):
                calculate(self.db, "oxide_mass", [ore, grade])
            other = self.observation("oxide_grade", "2", "%", "Nd2O3", "concentrate")
            with self.assertRaises(ValueError):
                calculate(self.db, "oxide_mass", [ore, other])
