"""Train, independently evaluate and archive an extraction-only table role model."""

from argparse import ArgumentParser
from pathlib import Path

from au_ree_v3.contracts import canonical_json
from au_ree_v3.table_role_model import run_experiment
from au_ree_v3.table_role_trials import TableRoleTrials


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("labeled", "targets", "sources", "cas", "build", "bindings", "out", "artifact-cas"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    parser.add_argument("--code-commit", required=True)
    parser.add_argument("--ocr-audit", type=Path)
    args = parser.parse_args()
    assess = TableRoleTrials(sources=args.sources, cas=args.cas, build=args.build, bindings=args.bindings,
                            ocr_audit=args.ocr_audit)
    result = run_experiment(args.labeled, args.targets, args.out, args.artifact_cas,
                            assess=assess, code_commit=args.code_commit)
    print(canonical_json({"timing": result["timing"], "candidate_path_ready": result["candidate_path_ready"],
                          "downstream": result["downstream"]}))


if __name__ == "__main__":
    main()
