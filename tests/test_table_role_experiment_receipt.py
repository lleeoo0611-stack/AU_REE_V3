"""Check the frozen extraction experiment without training or reading publisher PDFs."""

import gzip
from hashlib import sha256
import json
from pathlib import Path
import tarfile
from unittest import TestCase

from au_ree_v3.table_role_model import audit_partitions, evaluate


ARTIFACT = Path(__file__).resolve().parents[1] / "docs/research/table_role_experiment_r86_v1.tar.gz"


def jsonl_gzip(body):
    return [json.loads(line) for line in gzip.decompress(body).splitlines() if line.strip()]


class FrozenTableRoleExperimentTests(TestCase):
    def test_pinned_weights_replay_the_issuer_family_holdout_and_adoption_measures(self):
        with tarfile.open(ARTIFACT) as archive:
            members = {entry.name: archive.extractfile(entry).read() for entry in archive if entry.isfile()}
        report = json.loads(members["experiment.json"])
        expected_files = set(report["artifacts"]) | {"experiment.json"}
        self.assertEqual(set(members), expected_files)
        for name, digest in report["artifacts"].items():
            self.assertEqual(sha256(members[name]).hexdigest(), digest, name)

        rows = jsonl_gzip(members["labeled_instances.jsonl.gz"])
        model = json.loads(members["model.json"])
        self.assertEqual(audit_partitions(rows), report["split"])
        scores, predictions = evaluate(model, rows)
        self.assertEqual(predictions, jsonl_gzip(members["holdout_predictions.jsonl.gz"]))
        self.assertEqual(scores, report["held_out_scores"])

        trials = jsonl_gzip(members["downstream_trials.jsonl.gz"])
        expected = jsonl_gzip(members["downstream_instances.jsonl.gz"])
        self.assertEqual({row["cell_id"] for row in trials}, {row["cell_id"] for row in expected})
        self.assertEqual(len(trials), 93)
        resource = scores["ROW"]
        baseline, measured = [resource[mode]["RESOURCE"]["precision"] for mode in ("rule", "model")]
        precision_passed = baseline is not None and measured is not None and measured >= baseline
        downstream = report["downstream"]
        gain = downstream["existing_science_gates_executed"] and downstream["model_passed"] > downstream["rule_passed"]
        self.assertEqual(report["candidate_path_ready"], precision_passed and gain)
        self.assertTrue(report["candidate_only"])
