"""Follow scoped catalogue links in bounded, auditable public-source batches."""

from hashlib import sha256
import json
from time import sleep
from urllib.parse import urlsplit

from .contracts import canonical_json
from .public_intake_schedule import intake_restricts_host
from .public_source_intake import PLAN_SCHEMA, intake_public_sources, load_public_intake_plan
from .source_link_discovery import discover_public_catalogues
from .sources import ContentStore


SCHEMA = "public-catalogue-walk-v1"


def _host(url):
    return urlsplit(url).hostname


def _follow_catalogues(row, entry, seen, restricted):
    parent = entry["catalogue"]
    for link in row["leads"]:
        url = link["url"]
        if (link["kind"] != "web-resource" or url in seen or _host(url) != _host(entry["url"])
                or _host(url) in restricted):
            continue
        xml_url = urlsplit(url).path.lower().endswith(".xml")
        if parent["adapter"] != "html" and (parent["adapter"] != "xml-feed" or not xml_url):
            continue
        policy = {key: value for key, value in parent.items() if key != "adaptive_witness"}
        if xml_url:
            policy["adapter"] = "xml-feed"
        yield {"url": url, "publisher_reference": entry["publisher_reference"], "transport": "http",
               "check_robots": True, "catalogue": policy}


def _wave_inputs(rows):
    return (canonical_json({"schema": PLAN_SCHEMA, "entries": rows}) + "\n").encode()


def _initial_state(plan, depth, width, backend, workers, min_interval):
    entries, plan_sha = load_public_intake_plan(plan)
    if len(entries) > width or any("catalogue" not in entry for entry in entries):
        raise ValueError("Walk needs catalogue seeds within the page budget")
    settings = {"max_depth": depth, "max_pages": width, "http_backend": backend,
                "workers": workers, "min_interval_seconds": float(min_interval)}
    return [{**entry, "check_robots": True} for entry in entries], plan_sha, settings


def walk_public_catalogues(plan, store, out, *, max_depth=1, max_pages=30, workers=4, min_interval=1.0,
                           http_backend="standard", replay=None, resume=False, pause=sleep, **intake_options):
    """Discover pages breadth-first using the existing intake, robots and CAS contracts."""
    if type(max_depth) is not int or not 0 <= max_depth <= 3 or type(max_pages) is not int or not 1 <= max_pages <= 100:
        raise ValueError("Walk limits are zero to three hops and up to 100 pages")
    if replay and resume:
        raise ValueError("Choose a finished walk replay or resume its existing output directory")
    entries, plan_sha, settings = _initial_state(plan, max_depth, max_pages, http_backend, workers, min_interval)
    content = ContentStore(store)
    previous = json.loads(content.read(replay)) if replay else None
    result = {"schema": SCHEMA, "use": "SOURCE_DISCOVERY_ONLY", "plan_sha256": plan_sha,
              "walk": settings, "waves": []}
    if previous and any(previous.get(key) != result[key] for key in ("schema", "plan_sha256", "walk")):
        raise ValueError("Walk replay requires its exact original seed plan and policy")
    seen, restricted, found = set(), set(), set()
    for depth in range(max_depth + 1):
        if not entries:
            break
        current = out / f"wave-{depth}"
        current.mkdir(parents=True, exist_ok=True)
        wave = current / "plan.json"
        raw = _wave_inputs(entries)
        wave.write_bytes(raw)
        prior = previous["waves"][depth] if previous else None
        marker = current / "public_source_intake_checkpoint.json"
        checkpoint = json.loads(marker.read_bytes())["checkpoint_sha256"] if resume and marker.exists() else None
        if depth and not replay and not checkpoint and min_interval:
            pause(min_interval)
        captured = intake_public_sources(
            wave, store, current, http_backend=http_backend, workers=workers, min_interval=min_interval,
            replay=prior["intake_sha256"] if prior else None, resume=checkpoint, checkpoint=True,
            pause=pause, **intake_options,
        )
        capture_sha = captured["receipt_sha256"]
        parsed = discover_public_catalogues(wave, store, current, intake_sha256=capture_sha)
        discovery_sha = parsed["receipt_sha256"]
        catalogue_rows = json.loads(content.read(discovery_sha))["entries"]
        found.update(lead["url"] for row in catalogue_rows for lead in row["leads"])
        result["waves"].append({"depth": depth, "plan_sha256": sha256(raw).hexdigest(), "pages": len(entries),
                                "intake_sha256": capture_sha, "discovery_sha256": discovery_sha})
        seen.update(entry["url"] for entry in entries)
        restricted.update(_host(row["url"]) for row in json.loads(content.read(capture_sha))["entries"]
                          if intake_restricts_host(row))
        parents = {entry["url"]: entry for entry in entries}
        next_entries = {}
        for row in catalogue_rows:
            for entry in _follow_catalogues(row, parents[row["url"]], seen, restricted):
                next_entries.setdefault(entry["url"], entry)
        entries = list(next_entries.values())[:max_pages - len(seen)]
    result.update(pages=len(seen), locators=len(found))
    if previous and result != previous:
        raise ValueError("Walk replay differed from its recorded receipt")
    raw = (canonical_json(result) + "\n").encode()
    digest = content.put(raw)
    (out / "public_catalogue_walk.json").write_bytes(raw)
    return {"status": "PASS" if found else "BLOCKED", "receipt_sha256": digest,
            "pages": len(seen), "locators": len(found)}
