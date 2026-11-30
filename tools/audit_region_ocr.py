"""Run a frozen exact-edition OCR workload using original PDF pixels."""

import argparse
import json
from pathlib import Path

from au_ree_v3.ocr_workload import run_ocr_workload
from au_ree_v3.registry import load_registry


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--manifest-sha256', required=True)
    cli.add_argument('--source-cas', type=Path, required=True)
    cli.add_argument('--regions', type=Path, required=True, action='append')
    cli.add_argument('--policy', type=Path, required=True)
    cli.add_argument('--model', type=Path, required=True)
    cli.add_argument('--registry', type=Path, required=True)
    cli.add_argument('--out', type=Path, required=True)
    cli.add_argument('--parse-cache', type=Path)
    args = cli.parse_args()
    registry = load_registry(args.registry)
    summary = run_ocr_workload(
        manifest_sha256=args.manifest_sha256, source_cas=args.source_cas, region_inputs=args.regions,
        policy_path=args.policy, model_path=args.model, out=args.out,parse_cache=args.parse_cache,
        project_families={row.project_id:row.developer.casefold() for row in registry.projects if row.developer},
    )
    print(json.dumps(summary,ensure_ascii=False))


if __name__ == '__main__':
    main()
