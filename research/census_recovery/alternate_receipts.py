"""Recover exact public proof from archived CAS transcripts, without inferring PDF dates."""

import json
import os
from collections import Counter, defaultdict
from pathlib import Path

import inputs as z
from au_ree_v3.census_discovery import ZONE
from au_ree_v3.contracts.temporal import evaluate_temporal
from au_ree_v3.sources import validate_edition_proofs


def archived(store):
    for path in sorted((store.root / "objects").iterdir()):
        with path.open("rb") as stream:
            if stream.read(1) != b"{":
                continue
        try:
            obj = json.loads(store.read(path.name))
        except (json.JSONDecodeError, UnicodeError):
            continue
        for ed in obj.get("editions") or []:
            if isinstance(ed, dict) and ed.get("kind") == "pdf":
                yield path.name, ed


def decide(store, ed):
    proofs = validate_edition_proofs(store, ed, ZONE)
    if not proofs:
        raise ValueError("No authenticated response")
    published = {p.public_on for p in proofs if p.kind == "PUBLISHER_EDITION_RECORD"}
    if len(published) > 1:
        raise ValueError("Publisher dates conflict")
    decision = evaluate_temporal(
        source_sha256=ed["sha256"],
        cutoff=z.board["cutoff"],
        observation_role="DOCUMENT",
        publication_date=next(iter(published), None),
        reported_publication_date=ed.get("publication_date"),
        available_date=ed.get("available_date"),
        acquired_at=ed["acquired_at"],
        reacquired_at=ed["reacquired_at"],
        evidence=proofs,
    )
    return dict(ed, temporal_decision=decision.to_dict())


def recover(source, store, inventory, target):
    selected = {}
    audit = {h: [] for h in inventory}
    groups = defaultdict(list)
    for pin, ed in archived(source):
        if ed["sha256"] in audit:
            groups[ed["sha256"], ed["receipt_sha256"]].append((pin, ed))
    for (h, receipt), versions in sorted(groups.items()):
        row = dict(receipt=receipt, archived_in=[pin for pin, _ in versions])
        audit[h].append(row)
        try:
            ed = decide(store, versions[0][1])
        except (KeyError, OSError, ValueError, TypeError) as error:
            row.update(error=str(error))
            continue
        td = ed["temporal_decision"]
        row.update(
            status=td["status"],
            publication_date=td["publication_date"],
            public_upper_bound=td["earliest_proven_public_date"],
            decision_id=td["decision_id"],
        )
        if td["status"] == "ELIGIBLE":
            selected[h] = ed
    z.save(target / "editions.json", [selected[k] for k in sorted(selected)])
    return audit


def response_supplement(store, records, inventory):
    """Register complete historical public GET responses, retaining the originating record."""
    from datetime import date
    from types import SimpleNamespace
    from au_ree_v3.sources import HttpResult, capture_edition, public_response_record

    profile = SimpleNamespace(timezone=ZONE, research_cutoff=date.fromisoformat(z.board["cutoff"]))
    for path in sorted(records):
        stream = path.read_bytes()
        for ordinal, row in enumerate(json.loads(stream)):
            h = row.get("sha256")
            if h not in inventory or row.get("status") != "FETCHED":
                continue
            response = HttpResult(
                payload=store.read(h),
                **{
                    k: row[k]
                    for k in ("status", "final_url", "at", "http_status", "response_mime", "detail")
                },
            )
            if not all(row[k] == val for k, val in public_response_record(response, store).items()):
                raise ValueError("Authentication mismatch between archived response and bytes")
            ref = store.put(stream)
            key = f"prior-public-get-{ref}-{ordinal}"
            seed = dict(
                url=row["url"],
                source_key=key,
                source_keys=[key],
                references=[ref],
                kind="pdf",
                historical_sha256=[],
                project_ids=sorted(
                    i for i, p in z.registry.items() if row.get("code") and p.listing_code == row["code"]
                ),
            )
            _, ed = capture_edition(seed, response, store, profile, defaultdict(list), defaultdict(list))
            if ed and ed["sha256"] == h:
                candidate = decide(store, ed)
                if candidate["temporal_decision"]["status"] == "ELIGIBLE":
                    yield dict(candidate, previous_response_sha256=ref, response_index=ordinal)


def uncovered(inventory, intakes):
    for path in intakes:
        for entry in z.read(path).get("entries", ()):
            inventory.pop((entry.get("response") or {}).get("sha256"), None)
    return inventory


def run():
    root = Path(os.environ["U"])
    dest = root / "other"
    store = z.ContentStore(root / "cas")
    fixed = z.read(Path(os.environ["T"]) / "oxide/inventory.json")
    missing = uncovered(fixed, root.parent.glob("au-ree-r*/*/public_source_intake.json"))
    z.save(dest / "missing.json", missing)
    audit = recover(z.store, store, missing, dest)
    absent = {h for h, records in audit.items() if not records}
    extra = list(response_supplement(store, z.D.glob("reacquire/alt*.json"), absent))
    z.save(dest / "supplement.json", extra)
    for ed in extra:
        td = ed["temporal_decision"]
        audit[ed["sha256"]].append(
            dict(
                receipt=ed["receipt_sha256"],
                archived_in=[ed["previous_response_sha256"]],
                response_index=ed["response_index"],
                status=td["status"],
                publication_date=td["publication_date"],
                public_upper_bound=td["earliest_proven_public_date"],
                decision_id=td["decision_id"],
            )
        )
    for values in audit.values():
        if not values:
            values.append(
                dict(status="EVIDENCE_UNBOUND", error="No replayable edition or full public GET record")
            )
        for record in values:
            if "status" not in record:
                record["status"] = "EVIDENCE_UNBOUND"
    z.save(dest / "findings.json", audit)
    print(
        len(audit), Counter(any(item["status"] == "ELIGIBLE" for item in rows) for rows in audit.values())
    )


if __name__ == "__main__":
    run()
