"""Replay deterministic OCR candidate stages on the unchanged native reference cohort."""

import argparse
import json
from pathlib import Path

from au_ree_v3.ocr_stage_audit import run_ocr_stage_audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--round-summary', type=Path, required=True)
    parser.add_argument('--prior-artifacts', type=Path, required=True)
    parser.add_argument('--cas', type=Path, required=True)
    parser.add_argument('--policy', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    options = parser.parse_args()
    receipt = run_ocr_stage_audit(round_summary=options.round_summary, prior_root=options.prior_artifacts,
                                  source_cas=options.cas, policy_path=options.policy, model_path=options.model, out=options.out)
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == '__main__':
    main()
