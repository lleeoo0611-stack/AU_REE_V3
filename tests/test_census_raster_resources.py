"""Regression checks for source-bound raster resource evidence."""

import unittest
from copy import deepcopy

from au_ree_v3.census_raster_resources import (
    agreed_raster_text, native_resource_summary, raster_plus_mark, verify_aggregate_ndpr, verify_resource_raster_precision,
)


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

    def test_aggregate_ndpr_requires_matching_literal_and_consistent_printed_intervals(self):
        native = {"ore_mt": "150", "treo_grade": "470", "ndpr": "101"}
        raster = {**native, "ore_mt": "149.92"}
        self.assertEqual(tuple(map(str, verify_aggregate_ndpr(native, raster))), ("101", "100.5", "101.5"))
        for changes in ({"ore_mt": "149.49"}, {"treo_grade": "471.00"}, {"ndpr": "102"}, {"ndpr": "101.0"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                verify_aggregate_ndpr(native, {**raster, **changes})
        with self.assertRaises(ValueError):
            verify_aggregate_ndpr({**native, "ndpr": "471"}, {**raster, "ndpr": "471"})

    def test_class_separator_accepts_plus_and_rejects_minus_diagonal_and_faint_marks(self):
        from PIL import Image

        plus = {(1, 2), (2, 1), (2, 2), (2, 3), (3, 2)}
        image = Image.new("L", (5, 5), 20)
        for point in plus:
            image.putpixel(point, 225)
        self.assertEqual(raster_plus_mark(image)["foreground"], sorted(plus))
        negatives = (({(1, 2), (2, 2), (3, 2)}, 225),
                     ({(1, 1), (1, 3), (2, 2), (3, 1), (3, 3)}, 225), (plus, 55))
        for points, lightness in negatives:
            with self.subTest(points=points, lightness=lightness), self.assertRaises(ValueError):
                image = Image.new("L", (5, 5), 20)
                for point in points:
                    image.putpixel(point, lightness)
                raster_plus_mark(image)
