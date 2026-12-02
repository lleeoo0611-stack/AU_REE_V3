"""Replay source-bound text candidates in a verified Census research build."""

import argparse
from pathlib import Path

from au_ree_v3.attribute_recovery import audit_recovered_text
from au_ree_v3.contracts import canonical_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("recovery", "build", "assets", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--historical-assets", type=Path)
    parser.add_argument("--display", type=Path, help="Matching verified Census display package with study scenarios")
    args = parser.parse_args()
    receipt = audit_recovered_text(args.recovery, args.build, args.assets, args.historical_assets, args.display)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(canonical_json(receipt) + "\n")


if __name__ == "__main__":
    main()
