"""Run the offline OCR audit against the explicitly pinned R85–R87 inputs."""

import argparse
from gzip import compress
import json
from pathlib import Path
from time import perf_counter

from .ocr_deletion_audit import audit_frozen_deletions
from .ocr_evidence_census import census_ocr_evidence
from .ocr_model_benchmark import DEFAULT_PROFILE, json_bytes, load_profile, paired_ocr_adoption
from .ocr_training_audit import rejected_training_lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docs", type=Path, default=Path("docs/research"))
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--region-policy", type=Path, default=Path("config/research_profiles/region_ocr_v1.json"))
    for name in ("r85-artifacts", "training-manifest", "training-assets", "training-cas", "source-manifest",
                 "source-cas", "stock-fast", "visual-review", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    archive = args.docs / "ocr_finetune_r87_v1.tar.gz"
    visual_review = json.loads(args.visual_review.read_bytes())["reviews"]
    timing = {}
    tasks = (
        ("paired-adoption", lambda: paired_ocr_adoption(archive, load_profile(args.profile)[0]), False),
        ("training-audit", lambda: rejected_training_lines(
            archive, args.training_manifest, args.training_assets, args.training_cas), False),
        ("deletion-audit", lambda: audit_frozen_deletions(
            args.docs / "round_summary_r85.json", args.r85_artifacts, args.source_cas,
            args.region_policy, args.stock_fast), True),
        ("evidence-census", lambda: census_ocr_evidence(
            args.docs, args.source_manifest, args.source_cas, visual_review=visual_review, timing=timing), True),
    )
    for name, task, compressed in tasks:
        start = perf_counter()
        data = task()
        timing[name] = perf_counter() - start
        payload = json_bytes(data)
        suffix = ".json.gz" if compressed else ".json"
        (args.out / (name + suffix)).write_bytes(compress(payload, mtime=0) if compressed else payload)
    (args.out / "audit-timing.json").write_bytes(json_bytes(timing))


if __name__ == "__main__":
    main()
