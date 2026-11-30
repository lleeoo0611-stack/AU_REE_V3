"""Build original-visible line image pairs for offline OCR evaluation and training."""

import argparse
import json
from pathlib import Path

from au_ree_v3.ocr_corpus import build_ocr_corpus
from au_ree_v3.registry import load_registry


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source-cas", "fixed-manifest", "fixed-cas", "registry", "policy", "model", "destination"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--pages-per-source", type=int, default=6)
    parser.add_argument("--lines-per-source", type=int, default=16)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    result = build_ocr_corpus(
        source_cas=args.source_cas, manifest_sha256=args.manifest_sha256,
        developers={item.project_id: item.developer for item in load_registry(args.registry).projects},
        fixed_manifest=args.fixed_manifest, fixed_cas=args.fixed_cas, policy_path=args.policy, model=args.model,
        destination=args.destination, pages_per_source=args.pages_per_source, lines_per_source=args.lines_per_source,
        workers=args.workers,
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
