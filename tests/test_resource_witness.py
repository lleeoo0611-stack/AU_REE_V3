"""Unseen synthetic layouts and wrong-column controls for sibling rereading."""
from decimal import Decimal
import unittest

from au_ree_v3 import resource_witness as w
from au_ree_v3.transformation_controls import recovered_quantity, resolve


class ResourceWitnessTests(unittest.TestCase):
    def row(self, quote, **changes):
        row = dict(page=5, id="sibling", statement_id="estimate", quote=quote, quantity="inf_treo_grade",
                   value="1200", unit="ppm", category="INFERRED_ONLY", metadata={}, project_id="p", sha256="sha")
        return {**row, **changes}

    def test_classified_pair_and_wrong_basis(self):
        lines = ["Inferred Resource of 26Mt at", "1,200ppm TREO."]
        proof = w.paired_text(self.row(" ".join(lines)), lines)
        self.assertEqual(recovered_quantity(proof, "inf_treo_kt"), (Decimal("31.2"), "kt"))
        for tail in ("TREO-CeO2", "TREO + Y₂O₃", "TREO excluding Ce", "REO"):
            raw = f"Inferred Mineral Resource of 26Mt @ 1,200ppm {tail}"
            with self.assertRaises(ValueError):
                w.paired_text(self.row(raw), [raw])
        self.assertEqual(list(w.classified_pairs("Measured and Indicated Resource of 20 Mt at 4% TREO")), [])

    def test_modifiers_and_missing_mass(self):
        label = "TREO + Y2O3"
        lines = ["COMBINED Tonnes HREO TREO + Y₂O₃", "Classification (Mt) (ppm) (ppm)", "Inferred 9 50 1200"]
        row = self.row(lines[-1], metadata={"native_chemical_label":label})
        self.assertEqual(w.combined_grade(row, lines)["basis"], label)
        for heading in ["COMBINED Tonnes HREO TREO", "COMBINED Tonnes HREO MREO"]:
            with self.assertRaises(ValueError):
                w.combined_grade(row, [heading,*lines[1:]])
        missing = "Inferred 50 1200"
        with self.assertRaises(ValueError):
            w.combined_grade(dict(row, quote=missing), [*lines[:2],missing])

    def test_split_class_weighted_mean_and_prior(self):
        lines = ["Tonnes TREO TREO + Y", "(000) (ppm) (ppm)", "Measured", "2000 300 310",
                 "Indicated", "1000 600 630"]
        row = self.row(lines[3], value="400")
        self.assertEqual(recovered_quantity(w.split_class(row, lines),"mi_treo_kt"),(Decimal("1.2"),"kt"))
        with self.assertRaises(ValueError):
            w.split_class(dict(row,value="450"),lines)

    def test_printed_subtotals_do_not_cross_cutoffs(self):
        lines = ["Table 3: Resources at 10%","Tonnes TREO Contained", "Classification (Mt) (%) TREO (t)",
                 "Measured Subtotal 2 1 20,000", "Indicated Subtotal 3 2 60,000", "Inferred Subtotal 4 2 80,000"]
        group = {"mi_ore_mt":[self.row("", category="MEASURED_INDICATED_TOTAL",value="5",unit="Mt")],
                 "inf_ore_mt":[self.row(lines[-1])], "mre_scope":[self.row(lines[0])]}
        self.assertEqual(recovered_quantity(w.printed_subtotals(group,lines),"mi_treo_kt"),(Decimal(80),"kt"))
        with self.assertRaises(ValueError):
            w.printed_subtotals(group,[*lines[:4],"Table 4: Resources at 20%",*lines[4:]])

    def test_paired_percentage_column_and_wrong_share(self):
        lines = ["In-Situ Grades", "Category Nd₂O₃ Pr₆O₁₁ Dy₂O₃ Tb₄O₇ TREO",
                 "Unit ppm % TREO ppm % TREO ppm % TREO ppm % TREO ppm",
                 "Total 100 10% 30 3% 10 1% 2 0.2% 1000"]
        row = self.row(lines[-1],basis="Pr6O11",value="30")
        self.assertEqual(recovered_quantity(w.paired_share(row,lines),"ndpr"),(Decimal(130),"ppm"))
        for change in ["Total 100 10% 30 4% 10 1% 2 0.2% 1000","Total 100 10% 3% 10 1% 2 0.2% 1000"]:
            with self.assertRaises(ValueError):
                w.paired_share(dict(row,quote=change), [*lines[:3],change])

    def test_basket_price_column_excluded(self):
        lines = ["Table 3: Resource-Based basket",
                 "Element Price US$/kg % of TREO Basket Price US$/Kg % of Basket Price",
                 "Dy2O3 800 4% 32 60%", "Tb4O7 900 1% 9 12%", "Pr6O11 50 3% 1.5 10%", "Nd2O3 40 10% 4 18%"]
        row = self.row(lines[2],unit="% of TREO",basis="Dy2O3",value="4")
        first = w.basket(row,lines)
        self.assertEqual(recovered_quantity(first, "magnet_reo"), (Decimal(18),"% of TREO"))
        with self.assertRaises(ValueError):
            w.basket(row,[*lines, lines[-2]])

    def test_continuation_requires_same_table_and_balance(self):
        lines = ["Mineral Material TREO MREO Pr6O11 Nd2O3", "Mt ppm %TREO ppm ppm",
                 "Grand Total 9 1000 17.0 50 100", "Resources continued", "Mineral Dy2O3 Tb4O7",
                 "Category ppm ppm", "Grand Total 16 4"]
        row = self.row(lines[2],unit="% of TREO",value="17")
        self.assertEqual(recovered_quantity(w.direct_panel(row,lines),"ndpr"),(Decimal(150),"ppm"))
        for change in [["Table 2: Resources continued", *lines[4:]], [*lines[3:-1],"Grand Total 18 6"]]:
            with self.assertRaises(ValueError):
                w.direct_panel(row,[*lines[:3],*change])

    def test_adjacent_page_requires_material_class_cutoff_and_project(self):
        title = "Estimate of Mineral Resources for Anonymous Project"
        label = "Oxides in ore. Cutoff TREO - CeO2"
        parent = [title,label,"MREO","All Inferred 1 400 4 1000 170"]
        next_page = [title,label,"(domain) Total Pr6O11 Nd2O3 Tb4O7 Dy2O3",
                     "class (ppm) (ppm) (ppm) (ppm) (ppm) (ppm)","All Inferred 400 1000 50 100 4 16"]
        common = self.row(parent[-1],material="WHOLE_ORE")
        group = {"magnet_reo":[dict(common,value="170",metadata={"group_definition":{"members":w.MAGNET_OXIDES}})],
                 "inf_treo_grade":[dict(common,value="0.1",unit="%")]}
        proof = w.adjoining_panel(group,parent,next_page)
        self.assertEqual(recovered_quantity(proof, "hree_dytb"), (Decimal(20), "ppm"))
        for i,bad in [(0,title+"2"),(1,"Oxides in concentrate. Cutoff TREO - CeO2"),
                      (4,"All Inferred 200 1000 50 100 4 16")]:
            with self.assertRaises(ValueError):
                w.adjoining_panel(group,parent,[*next_page[:i],bad,*next_page[i+1:]])

    def test_multiple_editions_and_ineligible_parent_abstain(self):
        phrase="Inferred Mineral Resource of 11Mt @ 1,200ppm TREO"
        source=self.row(phrase)
        previous={"result":"abstained"}
        groups={("s","sha"):{"inf_treo_grade":[source]},("s2","other"):{"inf_treo_grade":[dict(source,sha256="other")]}}
        self.assertEqual(resolve(groups,"inf_treo_kt",previous,lambda *_:[phrase])["result"],"abstained")
        groups.pop(("s2","other"))
        source["metadata"]["usable_as_parent_operand"]=False
        self.assertEqual(resolve(groups,"inf_treo_kt",previous,lambda *_:[phrase]),previous)
