"""Read the fixed display and group work by existing evidence and upstream dependencies."""

import json, os, gzip
from pathlib import Path
from au_ree_v3.sources import ContentStore
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.registry import load_registry

W = Path(os.getenv("W", Path(__file__).resolve().parents[1]))
D = Path(os.getenv("D", W.parent / "au-ree-r341"))
R = Path(os.getenv("R", W.parent / "au-ree-r342"))
base = W / "base"


def read(path):
    p = Path(path)
    with (gzip.open if p.suffix == ".gz" else open)(p, "rt", encoding="utf-8") as f:
        return json.load(f)


def save(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + f".{os.getpid()}.tmp")
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str) + "\n"
    tmp.write_bytes(gzip.compress(raw.encode(), mtime=0) if p.suffix == ".gz" else raw.encode())
    tmp.replace(p)


board = read(base / "census_candidate_r342.json.gz")
pr = {p["project_id"]: p for p in board["projects"]}
ev = read(base / "census_evidence_r342.json.gz")
miss = {(x["project_id"], x["column_id"]): x for x in ev["dispositions"] if not x["added"]}
anchors = read(base / "A.json")
store = ContentStore(W / "cas")
registry = {
    p.project_id: p for p in load_registry("config/research_profiles/project_registry_2026-11-28.json").projects
}


def lane(k):
    i, f = k
    details = miss[k]["details"]
    if "editions" in details:
        return "restore"
    if "attributes" in details or "description" in details:
        return "descriptive"
    if "forecast" in details:
        return "forecast"
    if "geo" in details:
        return "geo"
    state = pr[i]["cells"]["mre_scope"]["status"]
    if state == "NO_SOURCE":
        return "restore"
    if state != "PRESENT":
        return "disclosure"
    if f.startswith("el_") or f in ("ndpr", "hree_dytb", "magnet_reo"):
        return "oxide"
    return "mass"


def keys(group):
    return sorted(k for k in miss if lane(k) == group or (group == "geo" and k[1] == "coordinates"))


def load_editions():
    inputs = list(read(base / "eligible.json.gz"))
    for label in ("disclosure", "restore", "mass", "oxide", "descriptive", "forecast", "geo"):
        path = W / label / "editions.json"
        if (
            label == "disclosure"
            and (early := W / label / "early/editions.json").exists()
            and len(read(early)) > len(read(path))
        ):
            path = early
        if path.exists():
            items = read(path)
            for x in items if isinstance(items, list) else items["editions"]:
                if (
                    x.get("kind") == "pdf"
                    and (x.get("temporal_decision") or {}).get("status") == "ELIGIBLE"
                    and store.path(x["sha256"]).exists()
                ):
                    inputs.append(x)
    return inputs


editions = load_editions()
survey = CensusSourceSurvey(editions, store.root)
