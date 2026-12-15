"""Resolve WA suffixed native registrations against unique base identifiers."""

import json
import re
import resource
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from time import monotonic

import inputs as z
from archive_locations import root, store
from archive_titles import day, names, verified
from geo_boundaries import with_query
from geo_fetch import base, read
from geo_project import representative

from au_ree_v3 import geography as gis
from au_ree_v3.contracts import canonical_json
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.sources import fetch_public, public_response_record

out = root / "wa"
new = {r["project_id"] for r in read(root / "locations/gains.json")}
rechecked = {a["project_id"] for a in read(root / "locations/findings.json")}
scopes = {
    p: x
    for p, x in read(base / "verified-groups.json").items()
    if x["region"] == "WA" and p not in new and p in rechecked
}


def series(t):
    m = re.fullmatch(r"([A-Z]+) (\d+)/(\d+)", t)
    if not m:
        raise ValueError(t)
    return f"{m[1]} {int(m[2]):02d}/{int(m[3])}"


def fetch(item, out=out, store=store):
    name, url = item
    path = out / (name + ".json")
    if path.exists():
        row = read(path)
        if row["requested_url"] != url:
            raise ValueError("Archived register request mismatch")
        return row
    reply = fetch_public(url, "GET", 40, 12000000, allow_redirects=False)
    row = dict(requested_url=url, **public_response_record(reply, store), headers=reply.headers)
    z.save(path, row)
    return row


def requests(history=False):
    wa = read(base / "states.json")["WA_TITLES_0"]["requested_url"]
    ids = sorted({series(t) for x in scopes.values() for t in x["titles"]})
    urls = {}
    for i in range(0, len(ids), 16):
        group = ids[i : i + 16]
        clause = " OR ".join("fmt_tenid LIKE '" + v + "%'" for v in group)
        if history:
            urls["historic-" + str(i)] = with_query(
                wa.replace("/3/query", "/15/query"), where=clause, outFields="*", returnGeometry="false"
            )
        else:
            urls["register-" + str(i)] = with_query(wa, where=clause, outSR="7844")
    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(fetch, urls.items()))


def native(t):
    kind, nums = series(t).split()
    region, number = nums.split("/")
    return f"{kind}{region}{int(number):05d}"


def resolve(rows):
    index = defaultdict(list)
    for rec in rows:
        body = json.loads(store.read(rec["sha256"]))
        if body["spatialReference"]["wkid"] != 7844:
            raise ValueError("Wrong native CRS")
        for f, ed in verified(rec, scopes):
            a = f["attributes"]
            key = a["tenid"].replace(" ", "")
            index[key].append((f, ed))
    return index


def unique(title, index):
    hits = index.get(native(title), [])
    if len(hits) != 1:
        return
    f, ed = hits[0]
    a = f["attributes"]
    if a["tenstatus"] != "LIVE" or not day(a["grantdate"]) <= z.board["cutoff"] <= day(a["enddate"]):
        return
    if a["fmt_tenid"] not in {series(title), series(title) + "-I"} or a["holdercnt"] != 1:
        return
    rings = f["geometry"]["rings"]
    if len(rings) != 1 or rings[0][0] != rings[0][-1]:
        return
    geom = dict(type="Polygon", coordinates=rings)
    return dict(
        licence=title,
        locator="tenid=" + a["tenid"] + " fmt_tenid=" + a["fmt_tenid"],
        crs="EPSG:7844",
        attributes=a,
        edition=ed,
        geometry_sha256=store.put(canonical_json(geom).encode()),
    )


def group(p, x, matched):
    refs = x["linked"]
    titles = set(x["titles"])
    if not titles or set(refs) != titles or len(matched) != len(titles):
        return
    if (
        not all(r["attributes"]["holder1"].strip() for r in matched)
        or len({r["attributes"]["holder1"] for r in matched}) != 1
    ):
        return
    if not any(r["attributes"]["fmt_tenid"].endswith("-I") for r in matched):
        return
    if any(set(s["titles"]) - titles for s in x["schedules"]):
        return
    if len({(r["sha256"], r["page"], r["quote"]) for r in refs.values()}) != 1:
        return
    anchor = next(iter(refs.values()))
    if anchor["temporal_decision"]["status"] != "ELIGIBLE":
        return
    if (
        anchor["scope_marker"].casefold() not in anchor["quote"].casefold()
        or gis.quoted_title_ids(anchor["quote"]) != titles
    ):
        return
    return representative(p, x, matched, store)


def past_titles(rows):
    """A retired title explains a failure. It cannot supply a live representative point."""
    by_title = defaultdict(list)
    for r in rows:
        data = json.loads(store.read(r["sha256"]))
        if data.get("error") or data.get("exceededTransferLimit"):
            raise ValueError("Incomplete historical edition")
        for feature, proof in verified(r, scopes):
            a = feature["attributes"]
            if a["tenstatus"] != "Dead" or day(a["enddate"]) > z.board["cutoff"]:
                continue
            by_title[a["tenid"].replace(" ", "")].append(
                dict(
                    title=a["fmt_tenid"],
                    ended=day(a["enddate"]),
                    reason=a["deathreason"],
                    receipt=proof["receipt_sha256"],
                    sha256=proof["source_sha256"],
                    temporal_decision_id=proof["temporal_decision"]["decision_id"],
                )
            )
    return by_title


def run():
    start = monotonic()
    responses = requests()
    index = resolve(responses)
    historic = past_titles(requests(history=True))
    findings = []
    gains = []
    old = {v["project_id"]: v for v in read(root / "locations/findings.json")}
    for p, x in sorted(scopes.items()):
        selected = [v for t in x["titles"] if (v := unique(t, index))]
        retired = {t: historic[native(t)] for t in x["titles"] if native(t) in historic}
        gain = group(p, x, selected) if not retired else None
        reason = old[p]["reason"]
        log = dict(titles=x["titles"], native_matches=selected, requests=[r["sha256"] for r in responses])
        if retired:
            log["retired"] = retired
            lines = [f"{t} {r['ended']} {r['reason']}" for t, rows in retired.items() for r in rows]
            reason = (
                f"WA 歷史登記顯示 {len(retired)}/{len(x['titles'])} 個舊權號已失效，須取得承接權號或官方礦址。"
                + "、".join(lines)
            )
        if gain:
            meta = gain["entry"]["evidence"]["metadata"]
            meta["status_basis"] = "PUBLISHER_EDITION_RECORD"
            reason = gain["note"] + " 原文權號對照 WA 唯一原生 TENID，保留官方 FMT_TENID 的 -I 後綴。"
            gains.append(dict(gain, method="geo", note=reason))
        findings.append(dict(project_id=p, column_id="coordinates", reason=reason, evidence=log))
    z.save(out / "gains.json", gains)
    z.save(out / "findings.json", findings)
    z.save(
        out / "metrics.json",
        dict(
            rechecked=len(scopes),
            queries=len(responses) * 2,
            retired_tenids=len(historic),
            gains=len(gains),
            unique_bases=len({series(t) for x in scopes.values() for t in x["titles"]}),
            matched_tenids=len(index),
            elapsed_s=monotonic() - start,
            peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        ),
    )


def register_rows(record, project, cas):
    """Pair a complete SARIG WFS response with its sealed capture for G-15."""
    from geo_register import edition, features, settings

    from au_ree_v3.sources import HttpResult, capture_edition

    key = "SA_EL"
    url = record["requested_url"]
    seed = dict(
        url=url,
        source_key=key,
        project_ids=[project],
        publisher="services.sarig.sa.gov.au",
        source_keys=[key],
        historical_sha256=[],
        references=[],
    )
    reply = HttpResult(
        **{
            k: record.get(k)
            for k in ("status", "final_url", "at", "http_status", "response_mime", "headers")
        },
        payload=cas.read(record["sha256"]),
    )
    receipt, _ = capture_edition(seed, reply, cas, settings, defaultdict(list), defaultdict(list))
    event = dict(
        key=key,
        url=url,
        sha256=record["sha256"],
        completed_at=record["at"],
        receipt_sha256=receipt["receipt_sha256"],
        response_mime=record["response_mime"],
        http_status=record["http_status"],
        bytes=record["bytes"],
    )
    journal = dict(requests=[event])
    journal["sha256"] = cas.put(canonical_json(journal).encode())
    raw, stamp, source = edition(event, journal, cas)
    return [
        dict(
            licence=t,
            locator=loc,
            crs=crs,
            attributes=a,
            edition=source,
            geometry_sha256=cas.put(canonical_json(shape).encode()),
        )
        for t, loc, crs, shape, a in features(key, raw, stamp, ())
    ]


def full_rights(project, e, rows, cas):
    """Only the complete non-commodity-limited schedule, with an exact holder per row."""
    from geo_register import titlelist

    ev = e["evidence"]
    m = ev["metadata"]
    h = ev["sha256"]
    ids = set(m["originals"])
    target = m["title_subject"]
    if not target or target not in z.registry[project].name or ids != set(titlelist(e["value"])):
        return
    clock = m["temporal_check"]
    if m["subject_project"] != project or clock["status"] != "ELIGIBLE" or clock["source_sha256"] != h:
        return
    for key in ("as_at", "schedule_header"):
        if not z.survey.witness(h, m[key]["page"], m[key]["quote"]):
            return
    matches = [r for r in rows if r["licence"] in ids]
    if {r["licence"] for r in matches} != ids or len({r["attributes"]["licencees"] for r in matches}) != 1:
        return
    linked = {}
    for r in matches:
        t = r["licence"]
        a = r["attributes"]
        witnesses = m["originals"][t]
        if len(witnesses) != 1:
            return
        witness = witnesses[0]
        quote = witness["quote"]
        if (
            not z.survey.witness(h, witness["page"], quote)
            or titlelist(quote) != [t]
            or not quote.endswith(target + " 100%")
            or a["licencees"] + " (100%)" not in quote
        ):
            return
        linked[t] = dict(
            witness,
            sha256=h,
            url=ev["url"],
            scope_marker=target,
            receipt_sha256=m["capture_sha256"],
            temporal_decision=m["temporal_check"],
        )
    return representative(project, dict(titles=sorted(ids), linked=linked), matches, cas)


def issuer_pages(p):
    for h in z.survey.sources(p, [], None):
        src = next(
            (
                s
                for s in z.survey.editions[h]
                if p in s["project_ids"] and s["temporal_decision"]["status"] == "ELIGIBLE"
            ),
            None,
        )
        if not src:
            continue
        for n, body in enumerate(z.survey.pages(h), 1):
            ref = dict(
                source_sha256=h,
                page=n,
                receipt_sha256=src["receipt_sha256"],
                temporal_decision=src["temporal_decision"],
            )
            yield [" ".join(line.split()) for line in body.splitlines()], ref


@lru_cache(maxsize=64)
def issuer_match(project, operator):
    """Accept exact registered operators, explicit 100% subsidiaries or direct issuer control."""

    def firm(s):
        return re.sub(r"\s+(?:LTD|LIMITED)$", "", s.upper().strip())

    reg = z.registry[project]
    if firm(reg.developer) == firm(operator):
        return dict(registered=reg.developer)
    if not reg.listing_code:
        return
    if operator.startswith(reg.developer.split()[0].upper() + " "):
        pattern = r"^" + re.escape(firm(operator)) + r" (?:LTD|LIMITED) AUSTRALIA 100(?:\.0)? 100(?:\.0)?$"
        for lines, ref in issuer_pages(project):
            header = next((s for s in lines if "investments in subsidiaries" in s.lower()), None)
            owner = next(
                (s for s in lines if reg.developer in s and "financial statements incorporate" in s), None
            )
            row = next((s for s in lines if re.fullmatch(pattern, s, re.I)), None)
            if header and owner and row:
                return dict(ref, owner=owner, header=header, row=row)
    control_clause = r"\bcontrols the " + re.escape(names(reg)) + r" Rare Earths? Project"
    for p, r in z.registry.items():
        if r.listing_code != reg.listing_code or firm(r.developer) != firm(operator):
            continue
        for lines, ref in issuer_pages(p):
            issuer = next((s for s in lines if s.upper().startswith(firm(operator) + " LIMITED ")), None)
            control = next((s for s in lines if re.search(control_clause, s, re.I)), None)
            if issuer and control:
                return dict(ref, ticker=r.listing_code, issuer=issuer, project=control)


def surrendered(title, a, dead):
    matches = dead.get(native(title), [])
    if len(matches) != 1:
        return
    feature, pin = matches[0]
    b = feature["attributes"]
    if b["tenstatus"] != "Dead" or b["deathreason"] != "Surrendered" or b["fmt_tenid"] != series(title):
        return
    interval = a.get("date_from"), a.get("date_to"), b.get("grantdate"), b.get("enddate")
    if None in interval:
        return
    start, finish, grant, end = interval
    if max(start, grant) > min(finish, end) or day(end) > z.board["cutoff"]:
        return
    return dict(
        historical=pin,
        registered=b["fmt_tenid"],
        report_from=day(start),
        report_to=day(finish),
        granted=day(grant),
        surrendered=day(end),
    )


def report_rights(project, archive, dead):
    target = names(z.registry[project])
    reports = defaultdict(list)
    for feature, pin in archive:
        a = feature["attributes"]
        declared = (a.get("project") or "").strip()
        if (
            declared.casefold() not in {target.casefold(), target.casefold() + " project"}
            or target.lower() not in a["title"].lower()
        ):
            continue
        if not a.get("operator") or "RARE EARTH ELEMENTS" not in (a["target_commodity"] or "").split("; "):
            continue
        link = issuer_match(project, a["operator"])
        if not link or not a["date_released"] or day(a["date_released"]) > pin["dataset_version_date"]:
            continue
        report = {k: a[k] for k in ("anumber", "title", "project", "operator")}
        report.update(
            wamex=pin, issuer=link, commodity=a["target_commodity"], released=day(a["date_released"])
        )
        for title in gis.quoted_title_ids(a["title"]):
            if match := surrendered(title, a, dead):
                reports[a["anumber"]].append(report | match)
    return [schedule(project, k, rows) for k, rows in sorted(reports.items())]


def schedule(project, number, rows):
    """Resolve a single WAMEX report. A JSON response may hold several announcements."""
    from au_ree_v3.census_field_binding import FIELD_RULES, latest_title_list

    rows.sort(key=lambda r: r["registered"])
    first = rows[0]
    base = dict(
        rule_id=FIELD_RULES["tenements"],
        sha256=first["wamex"]["source_sha256"],
        page=None,
        locator=f"WAMEX anumber={number}",
        quote=first["title"],
        published_at=first["released"],
    )
    candidates = [
        dict(base, clause=dict(value=r["registered"]), candidate_value=r["registered"]) for r in rows
    ]
    resolved = latest_title_list(candidates, z.registry[project])
    return dict(
        anumber=number,
        released=first["released"],
        rows=rows,
        schedule=resolved["candidate_value"] if resolved else None,
    )


def history_review(dated):
    if not dated:
        return "WAMEX 同名舊報告未同時證明登記業者、稀土與權號。"
    latest = max(r["released"] for r in dated)
    current = [r for r in dated if r["released"] == latest]
    declarations = {tuple(row["registered"] for row in report["rows"]) for report in current}
    if len(declarations) > 1:
        return f"WAMEX {latest} 同日不同報告權號有歧異。各份原文分列於歷史附表，不合併清單。"
    if not any(r["schedule"] for r in current):
        return f"WAMEX {latest} 最新交回報告未通過 R-TENEMENT-LIST-LATEST。保留逐份歷史證據。"
    return "政府歷史登記顯示權號已交回，僅列歷史附表。"


def register_pin(folder, key):
    """A cold replay can use either the response journal or the carried finding."""
    path = folder / (key + ".json")
    if path.exists():
        return read(path)
    return next(
        f["evidence"]["registers"][key]
        for f in read(folder / "findings.json")
        if key in f["evidence"]["registers"]
    )


def layer_fields(cas, r, field="properties"):
    if r["status"] != "FETCHED" or r["requested_url"] != r["final_url"]:
        raise ValueError(r["requested_url"])
    data = json.loads(cas.read(r["sha256"]))
    if data.get("error") or data.get("exceededTransferLimit"):
        raise ValueError("Incomplete official layer")
    return [f[field] for f in data["features"]]


def historic_sites(cas, p, e, pins, cutoff):
    from geo_register import titlelist

    titles = titlelist(e["value"])
    ended = {
        r["title"]: r["end_ymd"] for r in layer_fields(cas, pins["nsw_historic"]) if r["title"] in titles
    }
    if not ended or set(ended) != set(titles) or max(ended.values()) >= cutoff:
        return
    subject = names(z.registry[p]).lower().split()[0] + " project"
    markers = [
        r["deposit_name"]
        for r in layer_fields(cas, pins["nsw_euston"])
        if r["comm_type"] == "MINSND" and subject in (r["all_names"] or "").lower()
    ]
    if len(markers) > 1:
        return dict(ended=ended, deposits=markers)


def site_review(cas, p, e, record, cutoff):
    m = e["evidence"]["metadata"]
    reg = z.registry[p]
    if reg.state == "南澳大利亞州" and m.get("role") == "PROJECT_TENEMENT_SCHEDULE" and m.get("originals"):
        rows = register_rows(record("sa_rights"), p, cas)
        gain = full_rights(p, e, rows, cas)
        return "清冊權號未全部對上政府在冊資料。", ["sa_rights"], dict(titles=sorted(m["originals"])), gain
    if reg.state == "新南威爾斯州":
        pins = {k: record(k) for k in ("nsw_historic", "nsw_euston")}
        data = historic_sites(cas, p, e, pins, cutoff)
        if data:
            return (
                "新州歷史登記顯示原報兩號已到期，礦砂資料又列多個構成礦床，無單一同範圍點位。",
                list(pins),
                data,
                None,
            )
    if reg.state == "西澳大利亞州" and "resource scope" in reg.name and m.get("title_subject"):
        live = {
            r["fmt_tenid"]
            for r in layer_fields(cas, record("wa_licences"), "attributes")
            if r["tenstatus"] == "LIVE"
        }
        if live and live == gis.quoted_title_ids(e["value"]):
            data = dict(live=sorted(live), subject=m["title_subject"], sha256=e["evidence"]["sha256"])
            return (
                "母專案兩項礦權仍有效，該清單只列母專案，不能將整區中心配給個別資源範圍。",
                ["wa_licences"],
                data,
                None,
            )


def archive_evidence(p, reports, dead):
    located = [
        a["attributes"]["anumber"]
        for a, _ in reports
        if (a["attributes"]["project"] or "").strip().casefold() == names(z.registry[p]).casefold()
    ]
    dated = report_rights(p, reports, dead)
    data = dict(
        same_name_reports=located, historical_reports=dated, display_policy="R-TENEMENT-LIST-LATEST"
    )
    return history_review(dated), ["wam_project", "historical_titles"], data, None


def recheck_rights(work):
    """Read pinned public registers. A historical cross-check never supplies geometry."""
    from functools import partial

    from archive_inventory import predecessor

    start = monotonic()
    cas = z.ContentStore(work / "cas")
    folder = work / "locations"
    previous = predecessor(work)
    record = partial(register_pin, folder)

    def pending(key):
        for project in previous["projects"]:
            if project["cells"][key]["status"] not in ("PRESENT", "NOT_APPLICABLE"):
                yield project["project_id"], project["cells"]["tenements"]["entries"]

    sites = [p for p, _ in pending("tenements") if z.registry[p].state == "西澳大利亞州"]
    reports = verified(record("wam_project"), sites, cas, source_key="WA_WAMEX")
    dead = defaultdict(list)
    for f, r in verified(record("historical_titles"), sites, cas):
        dead[f["attributes"]["tenid"].replace(" ", "")].append((f, r))
    findings, gains = [], []

    def add(p, key, reason, refs, data, gain):
        if gain:
            gains.append(dict(gain, method="geo"))
            reason = gain["note"]
        proof = dict(data, registers={k: record(k) for k in refs})
        findings.append(dict(project_id=p, column_id=key, reason=reason, evidence=proof))

    for p in sites:
        add(p, "tenements", *archive_evidence(p, reports, dead))
    for p, entries in pending("coordinates"):
        for item in entries:
            review = site_review(cas, p, item, record, previous["cutoff"])
            if review:
                add(p, "coordinates", *review)
    z.save(folder / "gains.json", gains)
    z.save(folder / "findings.json", findings)
    stats = dict(
        gains=len(gains),
        rechecked=len(findings),
        wamex_rows=len(reports),
        retired_ids=len(dead),
        seconds=monotonic() - start,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    z.save(folder / "metrics.json", stats)
    print(stats)


if __name__ == "__main__":
    import os
    import sys
    from pathlib import Path

    if "--registered-rights" in sys.argv:
        target = Path(os.environ["V"])
        with using_pdf_parse_cache(target / "views"):
            recheck_rights(target)
    else:
        with using_pdf_parse_cache(root / "views"):
            run()


def historical_index(bundle, cas, cutoff):
    """An official dated layer, with exactly the same native record seen before cutoff.

    The earlier response proves the edition. It never supplies geometry, an old
    content hash for new bytes, or the publication date of a different record.
    """
    from urllib.parse import urlsplit
    from au_ree_v3.contracts.temporal import TemporalEvidence

    earlier = defaultdict(list)
    projects = sorted(bundle["assignments"])
    for row in bundle["earlier"]:
        for feature, record in verified(row, projects, cas, cutoff=cutoff):
            attrs = feature["attributes"]
            earlier[attrs["tenid"]].append((attrs, record))

    def lookup(url, sha, attrs):
        versions = earlier[attrs["tenid"]]
        if len(versions) != 1:
            return
        previous, proof = versions[0]
        path = urlsplit(url).path
        if not path.endswith("/MapServer/15/query") or urlsplit(proof["source_url"]).path != path:
            return
        if previous != attrs or not attrs.get("extract_date") or attrs.get("tenstatus") != "Dead":
            return
        public = proof["temporal_decision"]["earliest_proven_public_date"]
        if not day(attrs["extract_date"]) <= public <= cutoff:
            return
        return TemporalEvidence(
            sha, "PUBLISHER_EDITION_RECORD", public,
            proof["source_url"] + "#objectid=" + str(attrs["objectid"]) + "&receipt=" + proof["receipt_sha256"],
            proof["source_sha256"],
        )

    matched = defaultdict(list)
    for row in bundle["polygons"]:
        data = json.loads(cas.read(row["sha256"]))
        if data["spatialReference"]["wkid"] != 7844:
            raise ValueError("Unexpected native coordinate system")
        for feature, record in verified(row, projects, cas, cutoff=cutoff, edition_lookup=lookup):
            matched[feature["attributes"]["tenid"].replace(" ", "")].append((feature, record))
    return matched


def historical_row(title, matches, cas, cutoff):
    if len(matches) != 1:
        return
    feature, ed = matches[0]
    attrs = feature["attributes"]
    if attrs["fmt_tenid"] not in {series(title), series(title) + "-I"}:
        return
    if not attrs["grantdate"] or not attrs["enddate"] or day(attrs["enddate"]) > cutoff:
        return
    rings = feature["geometry"]["rings"]
    if not rings or any(len(r) < 4 or r[0] != r[-1] for r in rings):
        return
    # ArcGIS exterior rings are clockwise. Retain voids. Mixed multi-shell
    # inputs require a containment tree, so do not guess their parent shell.
    signed = [sum(x * v - y * u for (x, y), (u, v) in zip(r, r[1:])) for r in rings]
    if not signed[0] < 0 or 0 in signed:
        return
    if all(s > 0 for s in signed[1:]):
        geom = dict(type="Polygon", coordinates=rings)
    elif all(s < 0 for s in signed):
        geom = dict(type="MultiPolygon", coordinates=[[r] for r in rings])
    else:
        return
    return dict(
        licence=title, locator="tenid=" + attrs["tenid"] + " fmt_tenid=" + attrs["fmt_tenid"],
        crs="EPSG:7844", attributes=attrs, edition=ed,
        geometry_sha256=cas.put(canonical_json(geom).encode()),
    )


def schedule_links(pid, group, view, *, applications=()):
    """One issuer document must witness the complete set, including each licence and project."""
    titles = set(group["titles"])
    by_doc = defaultdict(dict)
    for anchor in [*group["linked"].values(), *group["schedules"]]:
        h, page, text = anchor["sha256"], anchor["page"], anchor["quote"]
        marker = anchor.get("scope_marker")
        if not marker or marker.casefold() not in text.casefold() or h not in view.editions or not view.witness(h, page, text):
            continue
        documents = [e for e in view.editions.get(h, []) if pid in e["project_ids"]
                     and e["temporal_decision"]["status"] == "ELIGIBLE"]
        if not documents:
            continue
        doc = min(documents, key=lambda e: e["receipt_sha256"])
        found = gis.quoted_title_ids(text)
        if found - titles:
            continue
        for title in sorted(found & titles):
            if title in applications and not gis.quoted_application(title, text):
                continue
            by_doc[h].setdefault(title, dict(
                sha256=h, url=doc["final_url"], page=page, quote=text, scope_marker=marker,
                temporal_decision=doc["temporal_decision"], receipt_sha256=doc["receipt_sha256"],
            ))
    return next((by_doc[h] for h in sorted(by_doc) if set(by_doc[h]) == titles), None)


def historical_point(pid, group, index, view, cutoff, *, output_cas=None):
    titles = sorted(set(group["titles"]))
    if not titles:
        return None, "NO_COMPLETE_SCHEDULE"
    store = output_cas or view.cas
    rows = [historical_row(t, index.get(native(t), []), store, cutoff) for t in titles]
    if not all(rows):
        return None, "INCOMPLETE_DATED_BOUNDARY"
    if len({r["edition"]["dataset_version_date"] for r in rows}) != 1:
        return None, "INCOMPLETE_DATED_BOUNDARY"
    rows, excluded = gis.historical_grants(rows)
    if not rows:
        return None, "NO_COMMON_GRANT_PERIOD"
    start = max(day(r["attributes"]["grantdate"]) for r in rows)
    end = min(day(r["attributes"]["enddate"]) for r in rows)
    if start >= end:
        return None, "NO_COMMON_GRANT_PERIOD"
    links = schedule_links(pid, group, view, applications={r["licence"] for r in excluded})
    if not links:
        return None, "NO_COMPLETE_SCHEDULE"
    granted = [r["licence"] for r in rows]
    gain = representative(pid, dict(titles=granted, linked=links), rows, store, issuer_view=view)
    e = gain["entry"]
    e["scope"] = "歷史礦權 " + start + " 至 " + end + " · " + e["scope"]
    # The original register remains in CAS. Contact addresses do not belong in the public delta.
    for polygon in e["evidence"]["metadata"]["polygons"]:
        polygon["attributes"] = {k: v for k, v in polygon["attributes"].items() if k not in {"holdername", "holderaddress"}}
    e["evidence"]["quote"] = canonical_json(e["evidence"]["metadata"]["polygons"][0]["attributes"])
    e["evidence"]["metadata"].update(
        historical_interval=[start, end], status_basis="PUBLISHER_EDITION_RECORD",
        subject_project=pid, role="HISTORICAL_TENEMENT_CENTROID",
    )
    if excluded:
        e["evidence"]["metadata"]["withdrawn_applications"] = [
            dict(licence=r["licence"], locator=r["locator"], edition=r["edition"],
                 attributes={k: r["attributes"][k] for k in
                             ("tenstatus", "deathreason", "grantdate", "startdate", "enddate")})
            for r in excluded
        ]
        e["scope"] += "（排除撤回且未獲核准的申請 " + ", ".join(r["licence"] for r in excluded) + "）"
    gain["note"] = e["scope"] + "。" + gain["note"]
    return gain, "HISTORICAL_TENEMENT_CENTROID"
