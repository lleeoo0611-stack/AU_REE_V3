"""Audit exact-public capture proofs and native geography links for recovered Census cells."""

from argparse import ArgumentParser
from pathlib import Path

from au_ree_v3.contracts import canonical_json
from au_ree_v3.historical_route_evidence import assess_route_evidence


def main():
    parser = ArgumentParser(description=__doc__)
    for key in ("recovery", "sources", "assets", "v2-root", "geography-receipt", "geography-assets", "out"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    parser.add_argument("--additional-source", type=Path, action="append", nargs=2, default=[],
                        metavar=("MANIFEST", "ASSETS"))
    parser.add_argument("--official-geography", type=Path, nargs=4,
                        metavar=("BINDINGS", "FIXED_MANIFEST", "EXPANDED_MANIFEST", "EXPANDED_ASSETS"))
    args = parser.parse_args()
    if args.out.exists():
        parser.error("select a new path for the immutable route evidence receipt")
    result = assess_route_evidence(
        recovery=args.recovery, sources=args.sources, assets=args.assets, v2_root=args.v2_root,
        geography_receipt=args.geography_receipt, geography_assets=args.geography_assets,
        additional_sources=args.additional_source, official_geography=args.official_geography,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as output:
        output.write(canonical_json(result) + "\n")
    print(canonical_json(result["counts"]))


if __name__ == "__main__":
    main()
