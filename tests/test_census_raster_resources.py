"""Regression checks for source-bound raster resource evidence."""

import unittest
from copy import deepcopy

from au_ree_v3.census_raster_resources import agreed_raster_text, native_resource_summary, verify_resource_raster_precision


class CensusRasterResourceTests(unittest.TestCase):
    def test_native_summary_witness_requires_the_same_class_and_treo_basis(self):
        phrase = "Indicated Mineral Resource of 60 Mt at 572 ppm TREO representing 40% of the total inventory"
        native = native_resource_summary(phrase, "Indicated")
        self.assertEqual(native, {"ore_mt": "60", "treo_grade": "572"})
        _, _, mass = verify_resource_raster_precision(native["ore_mt"], native["treo_grade"], "34,115")
        self.assertEqual(str(mass[0]), "34115")
        with self.assertRaises(ValueError):
            verify_resource_raster_precision("60.60", "572", "34,115")
        for other in (phrase.replace("Indicated", "Inferred"), phrase.replace("TREO", "TREO-Ce"),
                      phrase.replace("Mt", "kt"), phrase.replace("Mineral Resource", "Exploration Target")):
            with self.subTest(other=other), self.assertRaises(ValueError):
                native_resource_summary(other, "Indicated")

    def test_require_distinct_high_confidence_literal_views(self):
        reads = [
            {"render_sha256": "a", "tokens": [{"text": "39,540", "confidence": "91"}]},
            {"render_sha256": "b", "tokens": [{"text": "39,540", "confidence": "90"}]},
        ]
        self.assertEqual(agreed_raster_text(reads, "80"), "39,540")
        for digest, text, confidence in (
            ("a", "39,540", "90"), ("b", "39.540", "90"), ("b", "39,540", "79.9"),
        ):
            with self.subTest(digest=digest, text=text, confidence=confidence):
                differing = deepcopy(reads)
                differing[1] = {"render_sha256": digest, "tokens": [{"text": text, "confidence": confidence}]}
                with self.assertRaises(ValueError):
                    agreed_raster_text(differing, "80")

    def test_reported_contained_mass_must_intersect_ore_and_grade_product(self):
        _, _, tonnes = verify_resource_raster_precision("80.50", "500", "40,250")
        self.assertEqual(str(tonnes[0]), "40250")
        for grade, mass in (("500", "40.250"), ("500", "400,250"), ("5,000,000", "40,250")):
            with self.subTest(grade=grade, mass=mass):
                with self.assertRaises(ValueError):
                    verify_resource_raster_precision("80.50", grade, mass)
