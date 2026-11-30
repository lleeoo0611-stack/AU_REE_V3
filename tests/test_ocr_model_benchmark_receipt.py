"""Verify the frozen OCR holdout scores without retraining or rereading PDFs."""

from hashlib import sha256
import json
from pathlib import Path
import tarfile
from unittest import TestCase

from au_ree_v3.ocr_model_benchmark import aggregate_scores, validate_partitions


ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = ROOT / "docs/research/ocr_model_benchmark_r86_v1.tar.gz"
PROFILE = ROOT / "config/research_profiles/ocr_extraction_experiment_v1.json"


class FrozenOCRBenchmarkTests(TestCase):
    def test_pinned_predictions_reproduce_both_holdout_scores(self):
        with tarfile.open(ARTIFACT) as archive:
            receipt_bytes = archive.extractfile("benchmark.json").read()
            receipt = json.loads(receipt_bytes)
            manifest_name, manifest_sha = next(iter(receipt["corpora"].items()))
            manifest = archive.extractfile(manifest_name).read()
            prediction_rows = archive.extractfile("heldout_rows.json").read()
            timings = json.load(archive.extractfile("strict-stock-fast-timing.json"))
            training = json.load(archive.extractfile("strict-training-status.json"))
        profile = PROFILE.read_bytes()
        self.assertEqual(sha256(profile).hexdigest(), receipt["profile_sha256"])
        self.assertEqual(sha256(manifest).hexdigest(), manifest_sha)
        self.assertEqual([row["receipt_sha256"] for row in timings],
                         [sha256(receipt_bytes).hexdigest()] * 2)
        pairs = json.loads(manifest)["pairs"]
        validate_partitions(pairs)
        actual = json.loads(prediction_rows)
        self.assertEqual(len(actual), 574)
        self.assertEqual([(row["image_sha256"], row["text_sha256"], row["resource_table"]) for row in actual], [
            (row["image_sha256"], row["text_sha256"], row["resource_table"])
            for row in pairs if row["partition"] in {"holdout", "fixed_holdout"}
        ])
        stock = receipt["models"]["stock_fast"]
        self.assertEqual(stock["model_sha256"], json.loads(profile)["models"]["stock_fast"]["sha256"])
        self.assertEqual(sha256(prediction_rows).hexdigest(), stock["rows_sha256"])
        self.assertEqual(aggregate_scores(actual), stock["scores"])
        self.assertEqual(training["status"], "BLOCKED")
        self.assertIsNone(training["traineddata_sha256"])
