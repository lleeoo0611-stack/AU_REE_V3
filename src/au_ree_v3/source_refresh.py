"""Refresh unavailable CAS editions without changing the frozen release or its clocks."""

from collections import defaultdict
from datetime import date, datetime
from hashlib import sha256
import json
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from .contracts.temporal import TemporalDecision
from .sources import ContentStore, IntegrityError, capture_edition, fetch_public, public_responses
from .source_inventory import inventory_edition
from .census_input_diagnosis import CensusSourceSurvey

SCHEMA = "source-edition-refresh-v1"


def _plan(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["url"]].append(row)
    for url, group in sorted(groups.items()):
        keys = sorted({r["source_key"] for r in group})
        kinds = {r["kind"] for r in group}
        yield dict(url=url, kind=group[0]["kind"] if len(kinds) == 1 else None, publisher=group[0].get("publisher"),
                   project_ids=sorted({p for r in group for p in r["project_ids"]}), source_keys=keys,
                   source_key=keys[0], historical_sha256=sorted({r["sha256"] for r in group}),
                   references=sorted({r["receipt_sha256"] for r in group}))


def _inspect(edition, store, cutoff, timezone):
    h = edition["sha256"]
    result = inventory_edition((h, [edition]), store, cutoff, timezone)
    if result["integrity"] != "EXACT_SHA":
        raise IntegrityError("New edition cannot be read back")
    if edition["kind"] in ("json", "geojson"):
        parsed = {"status": "BLOCKED"}
        try:
            data = json.loads(store.read(h))
            if isinstance(data, dict) and isinstance(data.get("features"), list) and not data.get("error"):
                parsed = {"status": "FEATURES", "features": len(data["features"]),
                          "limit_exceeded": data.get("exceededTransferLimit", False)}
        except ValueError:
            pass
        result["parse"] = parsed
    if edition["kind"] == "pdf" and result["parse"]["status"].startswith("NATIVE_TEXT"):
        survey = CensusSourceSurvey([edition], store.root, research_timezone=timezone)
        rows = survey.native_rows(h, include_classified=True)
        result["classified_rows"] = len(rows)
        result["table_pages"] = sorted({r.physical_page for r in rows})
    return result


def _available(store, digest):
    if not store.path(digest).exists():
        return False
    store.read(digest)
    return True


def refresh_sources(sources, assets, out, *, fetcher=fetch_public, review_all=False):
    """Capture once per missing or registered URL. Only content with a verified receipt enters the live catalogue."""
    raw = sources.read_bytes()
    manifest = json.loads(raw)
    store = ContentStore(assets)
    timezone = ZoneInfo(manifest["timezone"])
    if review_all:
        manifest["cutoff"] = datetime.now(timezone).date().isoformat()
    profile = SimpleNamespace(timezone=timezone, research_cutoff=date.fromisoformat(manifest["cutoff"]))
    known = {row["sha256"] for row in manifest["editions"]}
    retained = {h for h in known if _available(store, h)}
    missing = known - retained
    plans = list(_plan(row for row in manifest["editions"] if review_all or row["sha256"] in missing))
    events, editions, checks = [], [], {}
    responses = public_responses(plans, "GET", 3, 45, 64 * 1024 * 1024, fetcher)
    prior = store.prior_captures()
    by_sha = defaultdict(list)
    for captures in prior.values():
        for ref, body in captures:
            by_sha[body["sha256"]].append((ref, body))
    for seed, response in zip(plans, responses, strict=True):
        event, edition = capture_edition(seed, response, store, profile, prior, by_sha)
        events.append(event)
        if edition:
            editions.append(edition)
            checks[edition["receipt_sha256"]] = _inspect(edition, store, manifest["cutoff"], timezone)
    usable = [row for row in editions if _readable(checks[row["receipt_sha256"]])]
    restored = {e["sha256"] for e in usable}
    data = dict(schema=SCHEMA, parent_sha256=sha256(raw).hexdigest(), cutoff=manifest["cutoff"],
                timezone=manifest["timezone"], requested_sha256=sorted(missing),
                removed_sha256=sorted(missing - restored), active_sha256=sorted(retained | restored),
                events=events, editions=editions, inventory=checks)
    if review_all:
        data["review_all"] = True
        data["schema"] = "rolling-source-review-v1"
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    pin = store.put(payload)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "refresh.json").open("xb") as f:
        f.write(payload)
    return {"refresh_sha256": pin, "requested": len(missing), "captured": len(editions),
            "removed": len(data["removed_sha256"]), "active": len(data["active_sha256"])}


def _readable(record):
    return (record["parse"]["status"] not in {"BLOCKED", "NATIVE_TEXT_EMPTY", "TEXT_EMPTY"}
            and record["temporal_editions"][0].get("decision_id") is not None)


def _checked_editions(data, manifest, store):
    requested = set(data["requested_sha256"])
    known = {r["sha256"] for r in manifest["editions"]}
    if not requested <= known:
        raise IntegrityError("Unknown retirement")
    plans = list(_plan(r for r in manifest["editions"] if data.get("review_all") or r["sha256"] in requested))
    captures = {e["receipt_sha256"]: e for e in data["editions"]}
    live = []
    for plan, event in zip(plans, data["events"], strict=True):
        if event["requested_url"] != plan["url"] or event["project_ids"] != plan["project_ids"]:
            raise IntegrityError("Refresh route mismatch")
        ref = event.get("receipt_sha256")
        if not ref:
            if event.get("sha256"):
                raise IntegrityError("Captured object has no receipt")
            continue
        row = captures.pop(ref)
        if (row["url"] != plan["url"] or row["sha256"] != event["sha256"]
                or row["project_ids"] != plan["project_ids"] or row["kind"] != plan["kind"]):
            raise IntegrityError("Edition does not match the registered source")
        record = _inspect(row, store, manifest["cutoff"], ZoneInfo(manifest["timezone"]))
        if record != data["inventory"][ref]:
            raise IntegrityError("Extraction changed on offline replay")
        if _readable(record):
            live.append(row)
    restored = {e["sha256"] for e in live}
    if (captures or sorted(requested - restored) != data["removed_sha256"]
            or sorted(known - requested | restored) != data["active_sha256"]):
        raise IntegrityError("Refresh partition drift")
    for digest in known - requested:
        store.read(digest)
    return live


def refresh_inventory(pin, manifest, parent, survey, editions, qualified, intakes, completion=None, registry=None, disclosures=None):
    """Revalidate the new editions before exposing them to any project resolver."""
    from .census_binding_publication import publication_inventory
    data = json.loads(survey.cas.read(pin))
    if data["schema"] == "rolling-source-review-v1" and data.get("review_all") is True:
        days = [event["acquired_at_research_timezone"][:10] for event in data["events"]]
        if not days or data["cutoff"] != max(days) or data["cutoff"] < manifest["cutoff"]:
            raise IntegrityError("Rolling cutoff differs from the last frozen capture day")
        manifest["cutoff"] = data["cutoff"]
    elif data["schema"] != SCHEMA or "review_all" in data:
        raise IntegrityError("Invalid refresh contract")
    if (data["parent_sha256"] != parent
            or any(data[k] != manifest[k] for k in ("timezone", "cutoff"))):
        raise IntegrityError("Refresh belongs to a different frozen manifest")
    live = _checked_editions(data, manifest, survey.cas)
    if completion:
        from .census_discovery import eligible_discoveries
        existing = set(data["active_sha256"])
        live.extend(eligible_discoveries(completion, registry, survey.cas, existing, manifest["cutoff"]))
    if data.get("review_all"):
        manifest["rolling_receipts"] = [r["receipt_sha256"] for r in live]
    removed = set(data["removed_sha256"])
    manifest["editions"] = [r for r in manifest["editions"] if r["sha256"] not in removed] + live
    for h in removed:
        for old in survey.editions.pop(h, ()):
            survey.editions_by_capture.pop(old.get("receipt_sha256"), None)
    for rows in editions.values():
        rows[:] = [e for e in rows if e["sha256"] not in removed]
    # inventory_edition already reproduced each decision from the raw capture proofs.
    # The publication audit may add an independent proof or revoke conflicting dates.
    for row in live:
        qualified[row["receipt_sha256"]] = TemporalDecision(**row["temporal_decision"])
    publications = publication_inventory(manifest, editions, qualified, survey, manifest["cutoff"], intakes, disclosures)
    scopes = {c["receipt"]: sorted(c["witnesses"]) for c in (completion or {}).get("catalogue_checks", ())
              if c["status"] == "registered"}
    for row in live:
        if row["receipt_sha256"] in scopes:
            row = dict(row, project_ids=scopes[row["receipt_sha256"]])
        if row["receipt_sha256"] not in qualified:
            continue
        survey.editions.setdefault(row["sha256"], []).append(row)
        survey.editions_by_capture[row["receipt_sha256"]] = row
        for pid in row["project_ids"]:
            current = editions[pid]
            if not any(e["sha256"] == row["sha256"] and e["receipt_sha256"] in qualified for e in current):
                current.append(row)
    return publications
