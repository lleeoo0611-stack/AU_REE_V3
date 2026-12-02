from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from au_ree_v3.ocr_model_benchmark import (
    DEFAULT_PROFILE, LineAssets, aggregate_scores, assess_interval_comparisons, assess_model_adoption, json_bytes,
    load_profile, model_path,
    score_text, validate_partitions,
)
from au_ree_v3.ocr_model_training import training_order
from au_ree_v3.sources import ContentStore


def pair(source, issuer, family, partition="train", page=1):
    return {"source_sha256": source, "physical_page": page, "bbox": [0, 0, 1, 1],
            "issuer_ids": [issuer], "family_ids": [family], "component_sha256": issuer,
            "partition": partition, "image_sha256": f"{source}-{page}"}


class OCRModelExperimentTests(unittest.TestCase):
    def test_trainer_order_cannot_reach_any_holdout(self):
        rows = [pair("x", "i", "f", page=i) for i in range(1, 9)]
        rows += [pair("y", "j", "g", "holdout"), pair("z", "k", "h", "fixed_holdout")]
        validate_partitions(rows)
        self.assertEqual(training_order(rows, 10), training_order(reversed(rows), 10))
        self.assertEqual({row["partition"] for row in training_order(rows, 10)}, {"train"})

    def test_source_family_issuer_and_image_leakage_rejected(self):
        base = pair("x", "i", "f")
        distinct = pair("y", "j", "g", "holdout")
        for field in ("source_sha256", "image_sha256", "family_ids", "issuer_ids"):
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValueError, "holdout leakage"):
                    validate_partitions([base, distinct | {field: base[field]}])

    def test_expected_empty_numeric_subset_has_no_cer(self):
        row = {"partition": "holdout", "resource_table": False} | score_text("Nd₂O₃", "Nd₂O₃")
        scores = aggregate_scores([row])["holdout"]
        self.assertEqual(scores["all"]["text"]["cer"], 0.0)
        self.assertIsNone(scores["all"]["numeric"]["cer"])
        self.assertIsNone(scores["resource_table"]["text"]["cer"])

    def test_numeric_cer_counts_comma_and_decimal_mismatches(self):
        rates = score_text("Total 1,000.5 45.2%", "Total 1000.5 45,2%")
        self.assertEqual(rates["numeric"]["edit_distance"], 2)
        self.assertEqual(rates["numeric"]["edit_operations"], {"deletion": 1, "substitution": 1})

    def test_cas_and_zip_return_same_exact_bytes_and_reject_tampering(self):
        with TemporaryDirectory() as work, ExitStack() as stack:
            root = Path(work)
            store = ContentStore(root / "cas")
            payload = b"consistent bytes"
            good = store.put(payload)
            bad = sha256(b"other bytes").hexdigest()
            archive = root / "pairs.zip"
            with ZipFile(archive, "w") as compressed:
                compressed.writestr(f"objects/{good}", payload)
                compressed.writestr(f"objects/{bad}", payload)
            self.assertEqual(LineAssets(stack, [archive]).read(good), LineAssets(stack, [store.root]).read(good))
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                LineAssets(stack, [archive]).read(bad)

    def test_best_is_unavailable_under_frozen_profile_and_wrong_fast_bytes_are_rejected(self):
        profile, _ = load_profile(DEFAULT_PROFILE)
        self.assertIsNone(model_path(profile, "stock_best", None))
        with TemporaryDirectory() as folder:
            file = Path(folder) / "eng.traineddata"
            file.write_bytes(b"Different edition")
            with self.assertRaisesRegex(ValueError, "differs"):
                model_path(profile, "stock_fast", file)

    def test_missing_best_cannot_be_substituted_by_successful_fast_evaluation(self):
        outcome = assess_model_adoption({"stock_fast": {"status": "PASS"},
                                         "stock_best": {"status": "BLOCKED"},
                                         "tuned": {"status": "BLOCKED"}}, None, None)
        self.assertEqual(outcome["status"], "BLOCKED")

    def test_model_gate_requires_numeric_gain_on_common_grouped_holdout(self):
        with TemporaryDirectory() as folder:
            results = ContentStore(Path(folder))
            profile, _ = load_profile(DEFAULT_PROFILE)
            def model(observed):
                rows = [{"partition": partition, "component_sha256": partition, "resource_table": True}
                        | score_text("Total 100", observed) for partition in ("fixed_holdout", "holdout")]
                return {"status": "PASS", "scores": aggregate_scores(rows),
                        "rows_sha256": results.put(json_bytes(rows))}
            best = model("Total 10")
            passing = {"stock_fast": best, "stock_best": best, "tuned": model("Total 100")}
            self.assertEqual(assess_model_adoption(passing, results, profile["evaluation"])["status"], "PASS")
            self.assertEqual(assess_model_adoption(passing | {"tuned": best}, results,
                                                  profile["evaluation"])["status"], "FAIL")


    def test_r87_interval_gate_compares_fallback_even_if_training_is_unavailable(self):
        with TemporaryDirectory() as folder:
            store = ContentStore(Path(folder))
            profile, _ = load_profile(DEFAULT_PROFILE)

            def evaluated(observations):
                rows = [{"partition": "holdout", "component_sha256": str(index), "resource_table": True,
                         "column_displacement": index} | score_text("Total 100.5", observed)
                        for index, observed in enumerate(observations)]
                return {"status": "PASS", "scores": aggregate_scores(rows),
                        "rows_sha256": store.put(json_bytes(rows))}

            fast = evaluated(["Total 200.5", "Total 200.5"])
            best = evaluated(["Total 100.5", "Total 100.5"])
            missing = {"status": "BLOCKED"}
            models = {"stock_fast": fast, "stock_best": best, "tuned": missing}
            outcome = assess_interval_comparisons(models, store, profile["evaluation"])
            self.assertEqual(outcome["stock_best_vs_stock_fast"]["status"], "PASS")
            self.assertEqual(outcome["tuned_vs_stock_best"]["status"], "BLOCKED")
            self.assertEqual(outcome["groups"]["stock_best"]["grouped_all"]["column_displacement_count"], 1)
            self.assertEqual(outcome["resamples"], 1999)
            self.assertEqual(outcome["groups"]["stock_best"]["grouped_all"]["confidence_interval"]["numeric"], [0, 0])

    def test_r87_interval_gate_rejects_lower_point_estimate_with_overlapping_intervals(self):
        with TemporaryDirectory() as folder:
            store = ContentStore(Path(folder))
            profile, _ = load_profile(DEFAULT_PROFILE)

            def evaluated(observations):
                rows = [{"partition": "holdout", "component_sha256": str(index), "resource_table": True}
                        | score_text("Total 100", observed) for index, observed in enumerate(observations)]
                return {"status": "PASS", "scores": aggregate_scores(rows),
                        "rows_sha256": store.put(json_bytes(rows))}

            best = evaluated(["Total 100", "Total 200"])
            tuned = evaluated(["Total 100", "Total 100"])
            models = {"stock_fast": best, "stock_best": best, "tuned": tuned}
            outcome = assess_interval_comparisons(models, store, profile["evaluation"])
            gated = outcome["tuned_vs_stock_best"]
            self.assertLess(gated["candidate_numeric_cer"], gated["baseline_numeric_cer"])
            self.assertEqual(gated["status"], "FAIL")
