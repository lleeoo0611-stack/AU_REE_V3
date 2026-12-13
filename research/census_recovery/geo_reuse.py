"""Reconcile a frozen title list with all its witnesses and dedicated resource statements."""

from collections import defaultdict
from pathlib import Path
from time import monotonic
import json, os, re, resource
from au_ree_v3 import geography as gis, government_title_editions as registers
from au_ree_v3.sources import (
    ContentStore,
    fetch_public,
    public_response_record,
    HttpResult,
    capture_edition,
)
from au_ree_v3.contracts import canonical_json
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from geo_register import titlelist, settings, edition, features
from geo_boundaries import with_query
from geo_project import representative, determine
from geo_fetch import read, base, store as frozen
from geo_wa import reviewed
from geo_scope import has_scope
import inputs as z

root = Path(os.environ["T"])
out = root / "geo"
store = ContentStore(root / "cas")


def vic_boundary(scopes, ids):
    numbers = {
        i[3:]
        for r in scopes.values()
        if r["region"] == "VIC"
        for h in r["originals"]
        for text in z.survey.pages(h)
        for i in titlelist(text)
        if i.startswith("MIN") and len(i) > 6
    }
    url = with_query(
        read(base / "expanded.json")["VIC"]["requested_url"],
        CQL_FILTER=" OR ".join("tno LIKE '%" + s + "'" for s in sorted(numbers)),
    )
    path = out / "register.json"
    if not path.exists():
        response = fetch_public(url, "GET", 45, 50000000, allow_redirects=False)
        z.save(path, dict(requested_url=url, **public_response_record(response, store)))
    r = read(path)
    if r["requested_url"] != url or r["final_url"] != url:
        raise ValueError("Different register request")
    seed = dict(
        url=url,
        source_key="VIC",
        project_ids=ids,
        publisher="opendata.maps.vic.gov.au",
        source_keys=["VIC"],
        historical_sha256=[],
        references=[],
    )
    reply = HttpResult(
        **{k: r.get(k) for k in ("status", "final_url", "at", "http_status", "response_mime", "headers")},
        payload=store.read(r["sha256"]),
    )
    receipt, ed = capture_edition(seed, reply, store, settings, defaultdict(list), defaultdict(list))
    if not ed:
        return []
    event = dict(
        key="VIC",
        url=url,
        sha256=r["sha256"],
        completed_at=r["at"],
        receipt_sha256=receipt["receipt_sha256"],
        response_mime=r["response_mime"],
        http_status=r["http_status"],
        bytes=r["bytes"],
    )
    journal = dict(requests=[event])
    journal["sha256"] = store.put(canonical_json(journal).encode())
    payload, day, record = edition(event, journal, store)
    return [
        dict(
            licence=t,
            locator=lid,
            crs=crs,
            attributes=attrs,
            edition=record,
            geometry_sha256=store.put(canonical_json(geometry).encode()),
        )
        for t, lid, crs, geometry, attrs in features("VIC", payload, day, [])
        if t.startswith("MIN")
    ]


def witness(p, h, n, quote, marker):
    ed = next(
        (
            e
            for e in z.survey.editions[h]
            if p in e["project_ids"] and e["temporal_decision"]["status"] == "ELIGIBLE"
        ),
        None,
    )
    if ed and z.survey.witness(h, n, quote):
        return dict(
            sha256=h,
            page=n,
            quote=quote,
            scope_marker=marker,
            url=ed["url"],
            receipt_sha256=ed["receipt_sha256"],
            temporal_decision=ed["temporal_decision"],
        )


def schedule(p, x, cell, rows):
    """Require every frozen, individually named schedule witness, not just the first quote."""
    for e in cell["entries"]:
        a = e["evidence"]
        meta = a["metadata"]
        refs = meta.get("title_witnesses", {})
        if not refs or meta.get("binding_basis") != "LATEST_PROJECT_TITLE_SCHEDULE":
            continue
        if set(refs) != set(x["titles"]) or set(titlelist(e["value"])) != set(refs):
            continue
        links = {}
        for t, ws in refs.items():
            for w in ws:
                text = w["quote"]
                marker = has_scope(text, p)
                if marker and titlelist(text) == [t] and text in meta["context_quote"]:
                    link = witness(p, a["sha256"], w["page"], text, marker)
                    if link:
                        links[t] = dict(link, locator=w["locator"])
        if set(links) != set(refs) or not rows:
            continue
        if {r["licence"] for r in rows} != set(links) or any(
            r["attributes"]["tenement_status"] != "Active" for r in rows
        ):
            continue
        if len({r["attributes"]["licencees"] for r in rows}) != 1:
            continue
        if any(
            r["attributes"]["licencees"].replace("Ltd", "Limited").lower()
            not in links[r["licence"]]["quote"].lower()
            for r in rows
        ):
            continue
        return x | dict(linked=links)


def resource_link(p, x, cell):
    """Resolve a split commentary via the specific area heading and an explicit all-contained clause."""
    if len(x["titles"]) != 1:
        return
    scope = re.search(r"—\s*(Block)\s*(\d+)\s+(\w+) resource scope$", z.registry[p].name, re.I)
    if not scope:
        return
    t = x["titles"][0]
    area = rf"\bBlock\s*{scope[2]}\b"
    for e in cell["entries"]:
        a = e["evidence"]
        meta = a["metadata"]
        anchor = meta.get("project_anchor")
        if not anchor or not meta.get("jorc_heading"):
            continue
        h = a["sha256"]
        pg = a["page"]
        first = " ".join(z.survey.pages(h)[anchor["page"] - 1].split())
        heading = re.search(
            area + rf"\s+{re.escape(scope[3])} Inferred Mineral Resource estimates", first, re.I
        )
        if not heading or anchor["quote"] not in first:
            continue
        quote = meta["context_quote"]
        marker = re.search(area + r" Mineral Resource", quote, re.I)
        if not marker or "all contained within" not in quote or gis.quoted_title_ids(quote) != {t}:
            continue
        original = z.survey.pages(h)[pg - 1]
        if gis.quoted_title_ids(original) != {t} or not marker[0] in original:
            continue
        w = witness(p, h, pg, a["quote"], marker[0])
        if w:
            return x | dict(linked={t: dict(w, statement=quote, anchor=anchor, scope_heading=heading[0])})


def mine_scope(p, x, available):
    reg = z.registry[p]
    m = re.fullmatch(r"(.+?) — (Area \d+) resource scope", reg.name, re.I)
    if not m:
        return
    schedule = {}
    matches = []
    for h in x["originals"]:
        for n, body in enumerate(z.survey.pages(h), 1):
            if not re.search(r"\bMIN\s*\d+", body):
                continue
            for line in body.splitlines():
                for r in available:
                    a = r["attributes"]
                    if r["licence"] not in titlelist(line):
                        continue
                    if all(
                        s.casefold() in " ".join(line.split()).casefold()
                        for s in [a["own_name"], m[1], "Current"]
                    ):
                        w = witness(p, h, n, " ".join(line.split()), m[1])
                        if w:
                            schedule[r["licence"]] = w
            text = " ".join(body.split())
            anchor = re.search(re.escape(m[1] + " " + m[2]) + r" MRE\b", text, re.I)
            if not anchor:
                continue
            loc = re.search(
                re.escape(m[2])
                + r" deposit is located [^.]{1,235}\. It sits within Mining Licence (MIN\s*\d+) wholly owned by \w+\.",
                text[anchor.start() :],
                re.I,
            )
            if not loc:
                continue
            quote = text[anchor.start() : anchor.start() + loc.end()]
            w = witness(p, h, n, quote, m[1] + " " + m[2])
            if w:
                matches.append((titlelist(loc[1])[0], w))
    if len({t for t, _ in matches}) != 1:
        return
    t, w = matches[0]
    if t in schedule:
        return x | dict(titles=[t], linked={t: dict(w, corroborating_schedule=schedule[t])})


def evaluate(p, x, cell, details, vic, log):
    sites = details["official_site_candidates"]
    rows = details["official_registers"]
    if sites:
        log["site_candidates"] = [r["locator"] for r in sites]
        return
    if x["region"] == "WA":
        s = resource_link(p, x, cell)
        if not s:
            return
        category, _, _ = determine(p, s, rows, details, sites)
        if category:
            return

        def emit(n, d):
            log.setdefault("binding_results", []).append(d["spec"])

        result = reviewed(p, s, emit)
        if result:
            result["entry"]["evidence"]["metadata"].update(
                issuer_scope=s["linked"], mcda_eligible=False, rule_id="G-15", representative_only=True
            )
            return result
        return
    if x["region"] == "VIC":
        s = mine_scope(p, x, vic)
        if not s:
            return
        rows = [r for r in vic if r["licence"] in s["titles"]]
    elif x["region"] == "SA":
        s = schedule(p, x, cell, rows)
        if not s:
            return
        for r in rows:
            store.put(frozen.read(r["geometry_sha256"]))
    else:
        return
    log["title_chain"] = s["linked"]
    category, _, _ = determine(p, s, rows, details, sites)
    if not category:
        return representative(p, s, rows, store)


def layer_readback(scopes, ids):
    """Recheck original layer bytes against the actual title identity, including lapsed records."""
    states = read(base / "states.json") | read(base / "expanded.json")
    wants = {p: set(scopes[p]["titles"]) for p in ids}
    nt = states["NT_TITLES"]["sha256"]
    nt_items = registers.nt_groups(
        frozen.read(nt), {t for p in ids if scopes[p]["region"] == "NT" for t in wants[p]}
    )
    wa = {}
    for key, r in states.items():
        if not key.startswith("WA_TITLES"):
            continue
        parsed = json.loads(frozen.read(r["sha256"]))
        if parsed.get("error") or parsed.get("exceededTransferLimit"):
            raise ValueError(key)
        for f in parsed["features"]:
            attrs = f["attributes"]
            wa[attrs["fmt_tenid"]] = dict(
                native_id=attrs["tenid"],
                status=attrs["tenstatus"],
                layer_sha256=r["sha256"],
                end_ms=attrs["enddate"],
            )
    ll = read(base / "boundaries.json")["NSW"]
    nsw = json.loads(frozen.read(ll["sha256"]))
    result = {}
    for p in ids:
        region = scopes[p]["region"]
        if region == "WA":
            result[p] = dict(
                active_layer={t: wa.get(t) for t in sorted(wants[p])},
                requests=[r["sha256"] for k, r in states.items() if k.startswith("WA_TITLES")],
            )
        elif region == "NT":
            result[p] = dict(
                sha256=nt,
                holder_checks={
                    t: dict(
                        occurrences=len(nt_items[t]),
                        registered_current=sum(hasattr(i, "grant") for i in nt_items[t]),
                    )
                    for t in sorted(wants[p])
                },
            )
        elif region == "NSW":
            result[p] = dict(sha256=ll["sha256"], matched=nsw["numberMatched"], query=ll["requested_url"])
    return result


def run():
    start = monotonic()
    out.mkdir(exist_ok=True, parents=True)
    doc = z.read("docs/research/census_candidate_r343.json.gz")
    pri = z.read("docs/research/census_evidence_r343.json.gz")
    works = {
        r["project_id"]: r
        for r in pri["dispositions"]
        if r["column_id"] == "coordinates" and r["outcome"] == "BLOCKED"
    }
    scopes = read(base / "verified-groups.json")
    tables = {p["project_id"]: p["cells"]["tenements"] for p in doc["projects"]}
    gains = []
    findings = []
    checks = layer_readback(scopes, works)
    vic = vic_boundary(scopes, [p for p in works if scopes[p]["region"] == "VIC"])
    for p, rec in works.items():
        x = scopes[p]
        log = dict(
            previous_candidate_id=doc["candidate_id"],
            titles=x["titles"],
            region=x["region"],
            issuer_sources=list(x["originals"]),
            rule="G-15",
            title_evidence=[e["evidence"]["sha256"] for e in tables[p]["entries"]],
        )
        log.update(checks.get(p, {}))
        log["title_rechecks"] = []
        for e in tables[p]["entries"]:
            a = e["evidence"]
            h = a.get("sha256")
            readback = bool(
                h
                and h in z.survey.editions
                and a.get("page")
                and a.get("quote")
                and z.survey.witness(h, a["page"], a["quote"])
            )
            log["title_rechecks"].append(
                dict(sha256=h, page=a.get("page"), locator=a.get("locator"), matched=readback)
            )
        gain = evaluate(p, x, tables[p], rec["evidence"], vic, log)
        if gain:
            gains.append(gain | dict(method="geo_reuse"))
            print(p, z.registry[p].name, gain["entry"]["value"])
        findings.append(
            dict(
                project_id=p,
                column_id="coordinates",
                evidence=log,
                reason=gain["note"] if gain else rec["reason"],
            )
        )
    z.save(out / "gains.json", gains)
    z.save(out / "findings.json", findings)
    stats = dict(
        elapsed_s=monotonic() - start,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        rechecked=len(works),
        gains=len(gains),
    )
    z.save(out / "metrics.json", stats)
    print(stats)


if __name__ == "__main__":
    with using_pdf_parse_cache(root / "views"):
        run()
