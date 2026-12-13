"""Rebuild the display from versioned evidence records and a separately mounted source CAS."""

import gzip, json, sys, os, subprocess
from pathlib import Path
from prepare import reference, freeze
from au_ree_v3.sources import ContentStore


def expand(pack, work):
    if work.exists() and any(work.iterdir()):
        raise ValueError("use an empty workspace")
    freeze(work)
    for nm, data in pack["files"].items():
        path = work / nm
        if not path.resolve().is_relative_to(work.resolve()):
            raise ValueError(nm)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = (json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n").encode()
        path.write_bytes(gzip.compress(raw, mtime=0) if nm.endswith(".gz") else raw)
    reference(Path(os.environ["CENSUS_CAS"]), work / "cas")
    src = ContentStore(work / "cas")
    for lane, objects in pack["cas_objects"].items():
        if not lane.isalpha():
            raise ValueError(lane)
        store = ContentStore(work / lane / "cas")
        for h in objects:
            if len(h) != 64 or not all(c in "0123456789abcdef" for c in h) or not src.path(h).is_file():
                raise ValueError("Required CAS object: " + h)
            os.link(src.path(h), store.path(h))


def main():
    root = Path(__file__).resolve().parent
    work = Path(os.environ["W"])
    path = root / "inputs.json.gz"
    pack = json.load(gzip.open(path))
    expand(pack, work)
    os.environ["HISTORICAL_BINDING"] = pack["historical_binding"]
    os.environ["R"] = str(work / "legacy")
    os.environ["D"] = str(work / "historical")
    raw = work / "historical/final-a/census_field_binding_loop.json.gz"
    if "--extract" in sys.argv:
        raw.parent.mkdir(parents=True, exist_ok=True)
        for module in ("mass", "forecast", "oxide", "disclosure"):
            (work / module / "views").mkdir(parents=True, exist_ok=True)
        raw.write_bytes(ContentStore(work / "cas").read(pack["historical_binding"]))
        subprocess.run([sys.executable, str(root / "disclosure_review.py"), "--new"], check=True)
        for job in (
            "disclosure_results",
            "descriptive_witnesses",
            "descriptive_run",
            "mass_yield",
            "forecast_run",
            "contrast_read",
            "restore_read",
            "restore_bind",
            "statement_revision",
            "oxide_recovery",
            "oxide_locations",
            "oxide_raster",
            "oxide_settlement",
            "oxide_report",
            "oxide_unlabelled",
            "geo_refresh",
        ):
            subprocess.run([sys.executable, str(root / (job + ".py"))], check=True)
    subprocess.run([sys.executable, str(root / "deliver.py")], check=True)


if __name__ == "__main__":
    main()
