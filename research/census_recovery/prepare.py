"""Reconstruct the reviewed worklist and reference the original CAS without changing it."""

import gzip, json, os, subprocess, re, hashlib
from pathlib import Path
from au_ree_v3.sources import ContentStore
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.contracts.temporal import TemporalDecision


def freeze(w):
    base = w / "base"
    base.mkdir(parents=True, exist_ok=True)

    def snapshot(file):
        f = base / file
        if not f.is_file():
            original = "bb5381669c1debd8173bea132dc2b9a1e0f5fcc2"
            f.write_bytes(subprocess.check_output(["git", "show", original + ":docs/research/" + file]))
        return f.read_bytes()

    summary = json.loads(snapshot("round_summary_r342.json"))
    for file, digest in summary["artifacts"].items():
        if hashlib.sha256(snapshot(file)).hexdigest() != digest:
            raise ValueError(file)
    proof = json.loads(gzip.decompress(snapshot("census_evidence_r342.json.gz")))
    board = json.loads(gzip.decompress(snapshot("census_candidate_r342.json.gz")))
    if board["candidate_id"] != summary["candidate_id"]:
        raise ValueError("parent candidate")
    uncovered = {
        (p["project_id"], f)
        for p in board["projects"]
        for f, c in p["cells"].items()
        if c["status"] not in ("PRESENT", "NOT_APPLICABLE")
    }
    ledger = {(x["project_id"], x["column_id"]) for x in proof["dispositions"] if not x["added"]}
    if uncovered != ledger or len(ledger) != 2212:
        raise ValueError(uncovered ^ ledger)
    return proof


def reference(src, target):
    obj = target / "objects"
    obj.mkdir(parents=True, exist_ok=True)
    if not (src / "objects").exists():
        return
    for file in (src / "objects").iterdir():
        if re.fullmatch("[a-f0-9]{64}", file.name) and not (obj / file.name).exists():
            try:
                os.link(file, obj / file.name)
            except FileExistsError:
                pass


def eligible(docs, proof, store):
    for doc in docs:
        h = doc["sha256"]
        if not store.path(h).is_file():
            continue
        with store.path(h).open("rb") as fh:
            if b"%PDF" not in fh.read(1024):
                continue
        for item in doc["captures"]:
            td = item.get("decision")
            if not td or td["status"] != "ELIGIBLE" or td["source_sha256"] != h:
                continue
            if not publication_bound(TemporalDecision(**td), proof["cutoff"]):
                continue
            yield dict(
                sha256=h,
                kind="pdf",
                receipt_sha256=item["capture_sha256"],
                project_ids=item["project_ids"],
                url=item["url"],
                final_url=item["url"],
                temporal_decision=td,
                display_temporal_key=td["decision_id"],
                integrity="EXACT_SHA",
            )
    for key in ("search/editions", "search/supplement/editions", "corporate/editions", "editions/editions"):
        docs = proof["sources"][key]
        for ed in docs if isinstance(docs, list) else docs["editions"]:
            if (
                ed["kind"] == "pdf"
                and (ed.get("temporal_decision") or {}).get("status") == "ELIGIBLE"
                and store.path(ed["sha256"]).exists()
            ):
                yield ed


if __name__ == "__main__":
    w = Path(os.environ["W"])
    d = Path(os.environ["D"])
    r = Path(os.environ["R"])
    proof = freeze(w)
    for path in [d / "cas-a", d / "reacquire/cas", d / "oxides/store", r / "snapshot/cas"]:
        reference(path, w / "cas")
    path = w / "base/eligible.json.gz"
    if not path.exists():
        docs = json.load(gzip.open(d / "final-a/census_field_binding_loop.json.gz"))["publication_audit"]
        ls = list(eligible(docs, proof, ContentStore(w / "cas")))
        path.write_bytes(gzip.compress(json.dumps(ls, sort_keys=True).encode(), mtime=0))
        print(len(ls), len({x["sha256"] for x in ls}))
