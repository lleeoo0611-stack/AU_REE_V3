"""Exercise original feature isolation, held-out metrics and read-only coefficient inference."""

from copy import deepcopy
import unittest

from au_ree_v3.table_role_model import FEATURE_VERSION, MODEL_VERSION, audit_partitions, evaluate, features, predict


def instance(identifier, role, *, split="TRAIN", task="ROW", baseline="OTHER", issuer=None):
    return {
        "instance_id": identifier, "task": task, "role": role, "source_sha256": identifier * 64, "physical_page": 19,
        "family": "family " + identifier, "issuer": issuer or ("issuer " + identifier), "project_id": "project " + identifier,
        "header": "Total" if role == "TOTAL" else "JORC Resource",
        "caption": "Mineral Resource at a cut-off of 1,000 ppm",
        "literal": "1500.5", "adjacent_rows": ["Indicated 160 Mt", "Inferred 1500 Mt"], "geometry": {"x_start": 0.5},
        "partition": split, "lexical_baseline": baseline, "provenance": {},
    }


def simple_model():
    return {"schema": MODEL_VERSION, "feature_version": FEATURE_VERSION, "tasks": {
        "ROW": {"classes": ["OTHER", "RESOURCE"], "features": ["heading:resource"], "weight_rows_hex": [[float(2).hex()]],
                "intercept_hex": [float(-1).hex()]},
        "COLUMN": None, "GRADE_SPECIES": None, "GRADE_UNIT": None,
    }}


class TableRoleModelTests(unittest.TestCase):
    def test_original_only_features_and_plain_coefficients(self):
        row = instance("a", "RESOURCE")
        alternate = {**row, "role": "ASSAY", "lexical_baseline": "RESERVE", "partition": "HOLDOUT",
                     "provenance": {"grade_species": "TreO"}, "issuer": "changed issuer name"}
        self.assertEqual(features(row), features(alternate))
        prediction = predict(simple_model(), row)
        self.assertEqual(prediction, predict(simple_model(), alternate))
        self.assertEqual(prediction["role"], "RESOURCE")
        self.assertEqual(predict(simple_model(), instance("b", "TOTAL"))["role"], "OTHER")

    def test_disjoint_family_issuer_sha_and_frozen_annotations(self):
        first = instance("a", "RESOURCE")
        holdout = instance("b", "ASSAY", split="HOLDOUT")
        self.assertEqual(audit_partitions([first, holdout])["sha_family_and_issuer_overlap"],
                         {"source_sha256": [], "family": [], "issuer": []})
        for column in ("source_sha256", "family", "issuer"):
            with self.subTest(column=column), self.assertRaisesRegex(ValueError, "leakage"):
                audit_partitions([first, {**holdout, column: first[column]}])
        frozen = {**first, "provenance": {"frozen_holdout": True}}
        with self.assertRaisesRegex(ValueError, "must stay"):
            audit_partitions([frozen, holdout])

    def test_prediction_abstention_and_metrics_do_not_modify_holdout(self):
        samples = [instance("a", "RESOURCE"), instance("b", "TOTAL", split="HOLDOUT", baseline="RESOURCE"),
                   instance("c", "RESOURCE", split="HOLDOUT", baseline="RESOURCE")]
        record = deepcopy(samples)
        scores, cases = evaluate(simple_model(), samples)
        self.assertEqual(samples, record)
        self.assertEqual(scores["ROW"]["rule"]["RESOURCE"]["precision"], 0.5)
        self.assertEqual(scores["ROW"]["model"]["RESOURCE"]["precision"], 1)
        self.assertEqual(scores["ROW"]["model"]["TOTAL"]["recall"], 0)
        self.assertIsNone(scores["COLUMN"]["rule"]["GRADE"]["precision"])
        self.assertEqual([case["instance_id"] for case in cases], ["b", "c"])

    def test_invalid_normalized_geometry_cannot_enter_model(self):
        with self.assertRaisesRegex(ValueError, "normalized"):
            features({**instance("a", "RESOURCE"), "geometry": {"width_fraction": 2}})
        with self.assertRaisesRegex(ValueError, "finite"):
            features({**instance("a", "RESOURCE"), "geometry": {"numeric_count": float("nan")}})
