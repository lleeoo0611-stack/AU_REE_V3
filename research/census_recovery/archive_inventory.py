"""Join orphaned PDF objects to their exact public intakes. Never infer a release date from a GET."""

import os
import gzip
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from au_ree_v3.census_public_disclosures import (
    exact_dated_asx_pdf,
    exact_public_response,
    public_intake_rows,
)
from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
from au_ree_v3.sources import ContentStore, is_public_https_url
import inputs as z

ZONE = ZoneInfo("Asia/Taipei")
U = Path(os.environ["U"])


def edition(store, pin, cutoff):
    url, sha, intake = pin["url"], pin["source_sha256"], pin["intake_sha256"]
    if not is_public_https_url(url):
        raise ValueError("NON_PUBLIC_LOCATOR")
    publication = None
    if url.startswith("https://announcements.asx.com.au/asxpdf/"):
        item, proof = exact_dated_asx_pdf(store, pin, ZONE)
        publication = proof.public_on
    else:
        rows = public_intake_rows(store, intake)
        response = exact_public_response(store, rows, url, "application/pdf")
        stamp = datetime.fromisoformat(response["at"])
        if response["sha256"] != sha or stamp.utcoffset() is None:
            raise ValueError("CAPTURE_MISMATCH")
        proof = TemporalEvidence(
            sha,
            "ARCHIVED_PUBLIC_CAPTURE",
            stamp.astimezone(ZONE).date().isoformat(),
            f"sha256:{intake}",
            intake,
        )
        item = dict(url=url, final_url=url, sha256=sha, receipt_sha256=intake, acquired_at=response["at"])
    decision = evaluate_temporal(
        source_sha256=sha,
        observation_role="DOCUMENT",
        cutoff=cutoff,
        publication_date=publication,
        acquired_at=item["acquired_at"],
        evidence=(proof,),
    )
    if decision.status != "ELIGIBLE":
        raise ValueError(decision.status)
    return dict(item, kind="pdf", project_ids=[], temporal_decision=decision.to_dict())


def collect(inventory, receipts, store):
    audit = {sha: [] for sha in inventory}
    docs = {}
    for sha, file in inventory.items():
        if not store.path(sha).is_file():
            os.link(file, store.path(sha))
        if not store.read(sha).startswith(b"%PDF"):
            raise ValueError(sha)
    for path in sorted(receipts):
        for row in z.read(path)["entries"]:
            sha = (row.get("response") or {}).get("sha256")
            if sha not in inventory or row["transport"] != "http":
                continue
            pin = dict(url=row["url"], source_sha256=sha, intake_sha256=store.put(path.read_bytes()))
            try:
                doc = edition(store, pin, z.board["cutoff"])
            except (ValueError, OSError) as exc:
                audit[sha].append(dict(pin, error=str(exc)[:140]))
                continue
            audit[sha].append(pin)
            if sha not in docs or precedence(doc) < precedence(docs[sha]):
                docs[sha] = doc
    return [docs[h] for h in sorted(docs)], audit


def precedence(item):
    return (not item["temporal_decision"]["publication_date"], item["acquired_at"], item["receipt_sha256"])


if __name__ == "__main__":
    items, audit = collect(
        z.read(Path(os.environ["T"]) / "oxide/inventory.json"),
        U.parent.glob("au-ree-r*/*/public_source_intake.json"),
        ContentStore(U / "cas"),
    )
    z.save(U / "archive_inventory.json", audit)
    z.save(U / "editions.json", items)
    print(len(items), next((x["error"] for r in audit.values() for x in r if "error" in x), None))


def verified_documents():
    """Each receipt class has a separate validator. Do not promote aliases into project memberships."""
    items = {}
    for file in ("editions.json", "other/editions.json", "other/supplement.json"):
        for ed in z.read(U / file):
            h = ed["sha256"]
            td = ed["temporal_decision"]
            if (
                h in items
                or td["status"] != "ELIGIBLE"
                or td["source_sha256"] != h
                or td["cutoff"] != z.board["cutoff"]
            ):
                raise ValueError("Ambiguous or ineligible archive member", h)
            items[h] = ed
    return items


def parent_delivery():
    info = z.read(U / "output/balance.json")
    (candidate,) = (k for k in info["files"] if k.startswith("census_candidate_"))
    tag = candidate.removeprefix("census_candidate_").split(".")[0]
    report = z.read(Path("docs/research") / f"round_summary_{tag}.json")
    if info != report["engineering"]["delivery"] or info["candidate"] != report["candidate_id"]:
        raise ValueError("Reader inputs differ from the recorded parent")
    return info, candidate


def predecessor(root):
    """Load a digest-pinned input for every reader. Never use a partial most-recent output."""
    if root == U:
        return z.read("docs/research/census_candidate_r344.json.gz")
    info, filename = parent_delivery()
    pin = info["files"][filename]

    board = json.loads(gzip.decompress(ContentStore(U / "cas").read(pin)))
    if info["candidate"] != board["candidate_id"] or board["cutoff"] != z.board["cutoff"]:
        raise ValueError("Parent ledger identity mismatch")
    return board


def estimate_fields(prefix):
    """Use the same parent ledger and keys for individual species and ore quantities."""

    info, _ = parent_delivery()
    rows = json.loads(ContentStore(U / "cas").read(info["ledger"]))
    return {
        (r["project_id"], r["column_id"])
        for r in rows
        if not r["added"] and r["group"] == "E" and r["column_id"].startswith(prefix)
    }


def verify_intake(store, ed, cutoff):
    """Reproduce the document's exact temporal decision from its original capture format."""
    from au_ree_v3.source_inventory import CheckedSourceBody, verify_source_edition
    from au_ree_v3.sources import source_json_bytes

    h = ed["sha256"]
    if "temporal_evidence" in ed:
        body = CheckedSourceBody(store, h, store.read(h))
        verified = verify_source_edition(ed, body, cutoff, ZONE)
        if verified["status"] != "ELIGIBLE":
            raise ValueError("Edition failed replay", h, verified["reason"])
        return ed
    pin = dict(url=ed["url"], source_sha256=h, intake_sha256=ed["receipt_sha256"])
    matched = edition(store, pin, cutoff)
    if source_json_bytes(matched["temporal_decision"]) != source_json_bytes(ed["temporal_decision"]):
        raise ValueError("Capture decision changed", h)
    return matched


def fresh_editions(root):
    """Keep all captures and project links. Each reader selects its own scope after byte verification."""
    store = ContentStore(root / "cas")
    return [
        verify_intake(store, ed, z.board["cutoff"])
        for folder in ("sources", "resources", "traits")
        for ed in z.read(root / folder / "editions.json")
        if ed["kind"] == "pdf"
        and ed["integrity"] == "EXACT_SHA"
        and ed["temporal_decision"]["status"] == "ELIGIBLE"
    ]
