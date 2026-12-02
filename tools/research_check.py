"""Run the repository's research verification commands."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from au_ree_v3.research_verification import main


if __name__ == "__main__":
    raise SystemExit(main())
