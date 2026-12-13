"""Resolve WA suffixed native registrations against unique base identifiers."""

import json
import re
import resource
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from time import monotonic

import inputs as z
from archive_locations import root, store
from archive_titles import day, verified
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


def fetch(item):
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


if __name__ == "__main__":
    with using_pdf_parse_cache(root / "views"):
        run()
