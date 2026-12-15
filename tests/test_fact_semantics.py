"""Fixed physical counterexamples, plus optional tests against the pinned private SQLite artifact."""
from collections import Counter
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import unittest

from au_ree_v3.fact_semantics import FACT_SCHEMA, enrich, refresh, resolve

DYS = "Dy2O3+Tb4O7"
ND = "Nd2O3+Pr6O11"
MAGNET = ND + "+" + DYS


def observation(quantity, value, unit, basis, **updates):
    row = dict(quantity=quantity, value=value, unit=unit, basis=basis, category="inferred",
               material="WHOLE_ORE", statement_id="statement", scope="estimate")
    return resolve(row | updates)


class MeaningTests(unittest.TestCase):
    def test_ore_and_species_are_different_dimensions(self):
        examples = (
            ("ndpr", "101", "ppm", ND, "ndpr_grade", "0.0101", None),
            ("hree_dytb", "10.5", "ppm", DYS, "dytb_grade", "0.00105", None),
            ("magnet_reo", "16.8", "kt", MAGNET, "magnet_reo", "16.8", None),
            ("ndpr", "26.4", "% of TREO", ND, "ndpr_share", "26.4", None),
            ("hree_dytb", "29,800", "t", DYS, "dytb", "29.8", "dytb"),
            ("hree_dytb", "≈5,000", "t", DYS, "dytb", "5", "dytb"),
            ("ndpr", "2.211", "kt", ND, "ndpr", "2.211", "ndpr"),
            ("hree_dytb", "0.1045", "kt", DYS, "dytb", "0.1045", "dytb"),
            ("ndpr", "1.5", "kg/t", ND, "ndpr_grade", "0.15", None),
            ("dytb", "1000", "kg", DYS, "dytb", "0.001", "dytb"),
            ("ndpr", "220", "kt", "Nd+Pr", "ndpr_element_mass", "220", None),
            ("magnet_reo", "25", "%", MAGNET, "magnet_grade", "25", None),
            ("magnet_reo", "15", "% of TREO", MAGNET, "magnet_share", "15", "magnet_share"),
            ("magnet_reo", "15", "%（組成）", MAGNET, "magnet_composition", "15", None),
            ("oxide_composition", "1.6", "%", "Dy2O3", "oxide_composition", "1.6", None),
        )
        for q, v, u, b, kind, target, goal in examples:
            with self.subTest(q=q, v=v, u=u):
                m = observation(q, v, u, b)
                self.assertEqual((m.kind, m.value, m.indicator), (kind, target, goal))
                self.assertEqual(m.approximate, int(v.startswith("≈")))
        incl = observation("ndpr", "22", "% of TREO (incl. Y₂O₃)", ND)
        self.assertEqual(incl.denominator, "TREO including Y2O3")

    def test_chemical_denominator_and_qualifiers(self):
        for alternative in ("HREE", "HREO", "Dy2O3+Tb2O3", "", "Nd2O3+Pr6O11+Dy2O3+Gd2O3"):
            self.assertIsNone(observation("hree_dytb", "5000", "t", alternative).indicator)
        self.assertIsNone(observation("ndpr", "1 to 5", "kt", ND).indicator)
        self.assertIsNone(observation("magnet_reo", ">21", "% of TREO", MAGNET).indicator)
        self.assertIsNone(observation("treo_grade", "900", "ppm", "TREO + Y2O3").indicator)
        for extra in (dict(status="conflict"), dict(status="model"), dict(unbound=True),
                      dict(material="HEAVY_MINERAL"), dict(material="WET_DRY")):
            self.assertIsNone(observation("treo_grade", "4", "%", "TREO", **extra).indicator)
        self.assertEqual(observation("reo_per_tonne", "1.6", "kg/t", "TREO").indicator, "reo_per_tonne")
        self.assertEqual(observation("magnet_share", "10", "%", MAGNET).indicator, "magnet_share")
        self.assertIsNone(observation("ndpr", "101 ppm", "kt", ND).indicator)

    def test_annual_supply_by_product(self):
        def rate(value, unit, basis, product, role="FORECAST"):
            ctx = dict(product_basis=product, role=role, period="annual average")
            return observation("forecast_annual_output", value, unit, basis, metadata=json.dumps(dict(context=ctx)))
        self.assertIsNone(rate("72,000", "oz/yr", None, "gold").indicator)
        self.assertIsNone(rate("30,000", "t/yr", None, "copper").indicator)
        self.assertIsNone(rate("50", "ktpa", "HMC", "heavy mineral concentrate").indicator)
        self.assertIsNone(rate("50", "wet tonnes per annum", "TREO", "wet product").indicator)
        self.assertEqual(rate("9", "tpa", "NDPR_OXIDE", "NdPr").kind, "annual_ndpr_oxide")
        result = rate("4.3", "kt/yr", "TREO", "contained TREO in concentrate", "ENGINEERING_PLAN")
        self.assertEqual((result.indicator, result.value, result.unit), ("annual_supply", "4300", "t/yr"))
        self.assertIn("ENGINEERING_PLAN", result.scenario)

    def test_native_context_list_never_authorizes_calculation(self):
        for metadata in ('{"context":["title","TREO"]}', '[{"TREO": "34 kg"}]', '{"context":null}'):
            item = observation("treo_grade", "110", "ppm", "TREO", metadata=metadata, unbound=True)
            self.assertIsNone(item.indicator)
            self.assertEqual(item.complete, 0)
            self.assertEqual(item.value, "0.011")
        malformed = observation("annual_supply", "50", "tpa", "TREO",
                                metadata='{"context":{"material_basis":["mixed"],"period":"annual"}}')
        self.assertIsNone(malformed.indicator)

    def test_native_analyte_and_process_evidence(self):
        composite = observation("printed:TREO + Y₂O₃", "2,500", "ppm", None)
        self.assertEqual((composite.species, composite.value, composite.unit), ("TREO + Y2O3", "0.25", "%"))
        self.assertIsNone(composite.indicator)
        unreported = observation("reported_quantity", "30", "tonnes", None)
        self.assertEqual((unreported.kind, unreported.value, unreported.complete), ("reported_mass", "0.03", 0))
        ore = observation("reported_quantity", "30", "ppm", None, species="Nd₂O₃")
        self.assertEqual((ore.kind, ore.species), ("oxide_grade", "Nd2O3"))
        self.assertIsNone(observation("annual_flow", "40", "tpa", "TREO").indicator)
        for q, v, unit in (("reported_currency_amount", "10", "A$ million"), ("pressure", "31", "MPa"),
                           ("specific_energy", "55", "kWh/t"), ("process_temperature", "95", "°C"),
                           ("distance", "13", "km")):
            obj = observation(q, v, unit, None)
            self.assertEqual((obj.value, obj.unit, obj.complete), (v, unit, 0))
            self.assertIsNone(obj.indicator)

    def test_native_precision_bound_by_explicit_conversion(self):
        conversion = {"from": "t", "to": "Mt", "power_of_ten": -6, "method": "exact-decimal-unit-transforms-v1"}
        proof = json.dumps({"unit_conversion": conversion})
        info = dict(precision='["122546250.5","122546251.5"]')
        m = observation("inf_ore_mt", "122.546251", "Mt", "ORE", anchor_meta=proof, **info)
        self.assertEqual((m.low, m.high), ("122.5462505", "122.5462515"))
        self.assertIsNone(observation("inf_ore_mt", "122.546251", "Mt", "ORE", **info).indicator)
        self.assertIsNone(observation("inf_ore_mt", "122.546251", "Mt", "ORE",
                                      anchor_meta=proof.replace("-6", "-3"), **info).indicator)


FIXED = """SELECT a.field,n.name,f.value,f.unit,f.id,f.project_id,s.kind,s.value,s.indicator,s.approximate,
                  f.status,f.lineage_id,s.reason,s.proof,s.low,s.high
           FROM archive_entry a JOIN fact f ON a.fact_id=f.id JOIN graph_node n ON n.id=f.project_id
           JOIN fact_semantic s ON s.fact_id=f.id
           WHERE a.section='cells' AND a.field IN ('ndpr','hree_dytb','magnet_reo','forecast_annual_output')
           ORDER BY f.id"""


@unittest.skipUnless(os.getenv("AU_REE_R365_DB"), "requires the private R365 database")
class FrozenTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        file = Path(os.environ["AU_REE_R365_DB"])
        self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(),
                         "f6638a1437cb96bfaefdf15d62949104a579c5ec67750ed48d0fe20a4a225b27")
        source = sqlite3.connect(f"file:{file}?mode=ro&immutable=1", uri=True)
        source.backup(self.db)
        source.close()
        self.db.execute("PRAGMA foreign_keys=ON")
        for ddl in FACT_SCHEMA:
            self.db.execute(ddl)
        self.db.execute("BEGIN")

    def test_all_facts_and_fixed_labels(self):
        d = self.db
        self.assertEqual(refresh(d)["total"], 2801)
        self.assertEqual(d.execute("SELECT count(*) FROM fact_semantic WHERE length(reason)>0").fetchone(), (2801,))
        rows = list(d.execute(FIXED))
        pool = json.dumps([r[:5] for r in rows], ensure_ascii=False)
        self.assertEqual(hashlib.sha256(pool.encode()).hexdigest(),
                         "b9fd612a7999d3c4e7cf6ccbfda44069a9e7c42d42e233470ddff45cebc29519")
        self.assertEqual((len(rows), len({r[5] for r in rows}), len({(r[5], r[0]) for r in rows})), (134, 43, 107))
        self.assertEqual(Counter(r[0] for r in rows),
                         dict(ndpr=31, hree_dytb=27, magnet_reo=33, forecast_annual_output=43))
        matches = set()
        for field, name, raw, unit, fid, pid, kind, value, indicator, approx, status, lid, reason, proof, low, high in rows:
            with self.subTest(fact_id=fid):
                self.assertTrue(reason and value)
                if field == "forecast_annual_output":
                    self.assertTrue(kind.startswith("annual_"))
                    self.assertEqual(indicator == "annual_supply", raw in {
                        "5,013 tonnes per annum", "590", "approximately 5", "3,041 tpa",
                        "approximately 1,860 tonnes per annum", "8,524 tpa", "~ 4,350 tpa",
                        "3,645 tpa", "approximately 9,300", "approximately 8,300", "10,500", "15,000"})
                    continue
                if unit in ("t", "kt"):
                    expected = {"hree_dytb": "dytb", "ndpr": "ndpr", "magnet_reo": "magnet_reo"}[field]
                    self.assertEqual(kind, expected)
                    if field == "hree_dytb" and unit == "kt":
                        self.assertEqual(Decimal(json.loads(proof)["component_sum_kt"]), Decimal(value))
                    if raw == "2.211":
                        self.assertEqual(status, "formal")
                        self.assertTrue(lid)
                    if raw == "≈5,000":
                        self.assertEqual((value, approx, low, high), ("5", 1, "4.5", "5.5"))
                    if raw == "29,800":
                        self.assertEqual(value, "29.8")
                elif unit.startswith("% of TREO"):
                    self.assertTrue(kind.endswith("_share"))
                elif unit == "%（組成）":
                    self.assertTrue(kind.endswith("_composition"))
                else:
                    self.assertTrue(kind.endswith("_grade"))
                    self.assertIsNone(indicator)
                matches.add((name.split()[0], raw))
        self.assertTrue({("Wudinna", "101"), ("Wudinna", "10.5"), ("Wudinna", "16.8"),
                         ("Mount", "≈5,000"), ("Mt", "29,800"), ("Redlings", "2.211"),
                         ("Redlings", "0.1045"), ("Nolans", "26.4")} <= matches)
        refresh(d)
        self.assertEqual(list(d.execute(FIXED)), rows)

    @unittest.skipUnless(os.getenv("AU_REE_R365_CAS"), "requires fixed original CAS")
    def test_reference_recovery(self):
        d = self.db
        cas = os.environ["AU_REE_R365_CAS"]
        recovered = enrich(d, cas)
        self.assertEqual(recovered["blocked"], {})
        self.assertEqual(len(recovered["component_ids"]), 15)
        self.assertEqual(enrich(d, cas), recovered)
        self.assertEqual(refresh(d)["total"], 2816)
        outputs = dict(d.execute("""SELECT species,value FROM fact WHERE origin='anchored material content'"""))
        self.assertEqual(int(outputs["Dy2O3"].replace(",","")) + int(outputs["Tb4O7"]), 4991)
        self.assertEqual(list(d.execute("PRAGMA foreign_key_check")), [])
