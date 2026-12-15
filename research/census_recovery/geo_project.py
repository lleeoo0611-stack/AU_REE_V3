"""Run the unique official site check before applying the display-only G-15 rule."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from time import monotonic
from zipfile import ZipFile
from io import BytesIO, StringIO
import csv, json, re, resource
from au_ree_v3 import geography as gis
from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_government_requery import coordinate_matches, fold_location_name
from au_ree_v3.native_geography import STATE_WFS, read_state_wfs_location
from au_ree_v3.contracts import canonical_json
from geo_fetch import read, save, base, store, routes
from geo_scope import aliases
from geo_site import deposit
from geo_wa import reviewed
import inputs as z


def native_reports(states):
    def raw(k):
        return store.read(states[k]["sha256"])

    sa = list(csv.DictReader(StringIO(raw("SA_ALL").decode("utf-8-sig", "replace"))))
    files = ZipFile(BytesIO(raw("ntgs-mineral-occurrences")))
    nt = list(csv.DictReader(StringIO(files.read("MINERALOCCURRENCES.csv").decode("utf-8-sig", "replace"))))
    reports = {}
    for p, c in z.keys("geo"):
        names = {fold_location_name(a) for a in aliases(p)}
        names.add(fold_location_name(z.registry[p].name.split(" — ")[0]))
        names.update(re.sub(" (?:rare earths?|ree(?: nb)?(?: exploration)?)$", "", t) for t in list(names))
        stateset = {
            "北領地": ["NT_TITLES", "ntgs-mineral-occurrences"],
            "南澳大利亞州": ["SA_ALL", "sarig-capabilities"],
            "新南威爾斯州": ["NSW_METINDEX"],
            "維多利亞州": ["VIC_MINSITE"],
            "塔斯馬尼亞州": ["TAS"],
            "昆士蘭州": ["QLD"],
        }
        sources = stateset.get(z.registry[p].state, [])
        sites = []
        for key in sources:
            if key == "ntgs-mineral-occurrences":
                sites.extend(
                    {
                        k: r[k]
                        for k in (
                            "NAME",
                            "MODAT_ID",
                            "COM_MAJOR",
                            "STATUS",
                            "LOC_ACCURY",
                            "EASTING",
                            "NORTHING",
                            "ZONE_MGA",
                        )
                    }
                    for r in nt
                    if fold_location_name(r["NAME"]) in names
                )
            if key == "SA_ALL":
                sites.extend(
                    {
                        k: r[k]
                        for k in (
                            "MINERAL_DEPOSIT_NO",
                            "DEPOSIT_NAME",
                            "DEPOSIT_CLASS",
                            "DEPOSIT_STATUS",
                            "COMMODITIES",
                            "LONGITUDE_GDA2020",
                            "LATITUDE_GDA2020",
                        )
                    }
                    for r in sa
                    if fold_location_name(r["DEPOSIT_NAME"]) in names
                )
            if key in STATE_WFS:
                fields = STATE_WFS[key]["fields"]
                payload = raw(key)
                sites.extend(
                    read_state_wfs_location(payload, key, str(a["properties"][fields[0]]))
                    for a in json.loads(payload)["features"]
                    if fold_location_name(a["properties"][fields[1]]) in names
                )
        reports[p] = dict(
            aliases=sorted(names), native_sites=sites, state_acquisition={k: states[k] for k in sources}
        )
    return reports, len(nt), len(sa)


def wa_screens(states, scopes, options):
    archives = read(Path("config/research_profiles/wa_tenement_bindings_v1.json"))["layers"]
    hits = {}
    all_titles = {t for r in scopes.values() if r["region"] == "WA" for t in r["titles"]}
    for key, row in states.items():
        if not key.startswith("WA_TITLES_") or not row.get("sha256"):
            continue
        raw = json.loads(store.read(row["sha256"]))
        if raw.get("exceededTransferLimit") or raw.get("error"):
            raise ValueError("partial WA title results")
        for f in raw["features"]:
            a = f["attributes"]
            t = a["fmt_tenid"]
            all_titles.add(t)
            hits[t] = dict(
                sha256=row["sha256"],
                request=row["requested_url"],
                tenstatus=a["tenstatus"],
                title_id=a["tenid"],
                extract_da=a["extract_da"],
            )
    archive_hits = {}
    for sha, crs in archives.items():
        archive_hits[sha] = gis.read_title_layer(z.store.read(sha), all_titles, crs)
    out = {}
    for p, x in scopes.items():
        if x["region"] != "WA":
            continue
        ids = sorted(set(x["titles"]) | {t for i in x["schedules"] for t in i["titles"]})
        known = {t: hits[t] for t in ids if t in hits}
        out[p] = dict(
            active_query_matches=known,
            additional_issuer_mentions=sorted(set(ids) - set(x["titles"])),
            query_receipts=[r["sha256"] for k, r in states.items() if k.startswith("WA_TITLES_")],
        )
        for sha, (crs, features) in archive_hits.items():
            groups = [
                dict(licence=t, geometry=f["geometry"], crs=crs)
                for t in ids
                if t in known and known[t]["tenstatus"] == "LIVE"
                for f in features.get(t, [])
                if f["properties"]["TENSTATUS"] == "LIVE"
            ]
            checks = {}
            for opt in options.get((p, "coordinates"), []):
                pt = opt["entry"]
                coords = (pt["longitude"], pt["latitude"])
                checks[opt["locator"]] = list(gis.contained_by_title(coords, groups)) if groups else []
            out[p].setdefault("historical_layers", {})[sha] = dict(
                crs=crs,
                live_licences=sorted({r["licence"] for r in groups}),
                contains=checks,
                use="spatial cross-check only, title schedule may be incomplete",
            )
    return out


def evidence_rows(rows, store=store):
    return [dict(row, geometry=json.loads(store.read(row["geometry_sha256"]))) for row in rows]


def representative(p, x, rows, store=store, *, issuer_view=None):
    selected = evidence_rows(rows, store)
    if len({r["crs"] for r in rows}) != 1 or len({r["edition"]["dataset_version_date"] for r in rows}) != 1:
        raise ValueError("Mixed edition or native CRS")
    if any(r["edition"]["temporal_decision"]["status"] != "ELIGIBLE" for r in rows):
        raise ValueError(p)
    ids = x["titles"]
    for t in ids:
        if len({canonical_json(r["attributes"]) for r in rows if r["licence"] == t}) != 1:
            raise ValueError("conflicting native identity")
        h = x["linked"][t]
        if not (issuer_view or z.survey).witness(h["sha256"], h["page"], h["quote"]):
            raise ValueError("lost original anchor")
    points = gis.tenement_centroid(selected)
    lon, lat = map(Decimal, points["wgs84"])
    xyz = [f"{lat:.6f}", f"{lon:.6f}"]
    editions = {r["edition"]["source_sha256"]: r["edition"] for r in rows}
    primary = rows[0]["edition"]
    native = [
        {k: v for k, v in r.items() if k != "edition"} | dict(sha256=r["edition"]["source_sha256"]) for r in rows
    ]
    loc = " / ".join(r["locator"] for r in rows)
    meta = dict(
        geometry_role=gis.TENEMENT_POINT_ROLE,
        representative_only=True,
        display_only=True,
        mcda_eligible=False,
        tenements=ids,
        polygons=native,
        editions=editions,
        issuer_scope=x["linked"],
        calculation=points,
        method=gis.TENEMENT_POINT_METHOD,
        native_crs=rows[0]["crs"],
        calculation_crs="EPSG:3577",
        crs="EPSG:4326",
        precision="6 decimal places for display only; location accuracy not inferred",
        rule_id="G-15",
        status_basis="CAPTURE_AS_EDITION",
        dataset_version_date=primary["dataset_version_date"],
        temporal_decision_id=primary["temporal_decision"]["decision_id"],
    )
    proof = dict(
        sha256=primary["source_sha256"],
        url=primary["source_url"],
        page=None,
        locator=loc,
        quote=canonical_json(rows[0]["attributes"]),
        published_at="",
        metadata=meta,
    )
    item = entry(
        ", ".join(xyz),
        "VERIFIED_GEOGRAPHY",
        proof,
        badges=["LOCATION_METHOD"],
        geometry_role=gis.TENEMENT_POINT_ROLE,
        coordinates=xyz,
        unit="degrees",
        scope=", ".join(ids),
        basis=gis.TENEMENT_POINT_METHOD,
        datum="WGS84",
        raw_value=points["wgs84"][1] + ", " + points["wgs84"][0],
    )
    return dict(
        project_id=p,
        column_id="coordinates",
        entry=item,
        note="G-15 礦權代表點。以 "
        + ", ".join(ids)
        + " 法定邊界在澳洲 Albers 等面積投影聯集取面積中心，轉 WGS84。只供展示，不代表礦床或礦場位置，不進 MCDA。",
    )


def determine(p, x, rows, details, sites):
    titles = set(x["titles"])
    invalid = titles - {r["licence"] for r in rows}
    unbound = titles - set(x["linked"])
    if len(sites) > 1:
        identities = "、".join(i["locator"] + " (" + i["candidate_value"] + ")" for i in sites)
        return (
            "DATA_GAP",
            "官方同名點位 " + identities + "。原件與礦權套疊無法唯一指認本案點位。",
            "取得同案礦床或礦場正式物件 ID 與原件對照。",
        )
    if len(sites) == 1:
        raise ValueError("unique official point must precede G-15")
    if x["region"] == "TAS":
        return (
            "ACCESS_BLOCK",
            "塔州 MRT 服務 "
            + details["state_acquisition"]["TAS"]["status"]
            + "，已改查 GA 圖層與本案原件，未找到可核對的現行界線。",
            "取得塔州公開登記圖層或可核對的發行人礦址資料。",
        )
    if not titles:
        return (
            "DATA_GAP",
            "官方點位未能確認專案，已登記文件中亦無可完整連結的礦權號清單。",
            "取得帶專案名稱及完整礦權號的有效原件。",
        )
    if x["region"] == "WA":
        live = {t for t, a in details["wa"]["active_query_matches"].items() if a["tenstatus"] == "LIVE"}
        invalid = titles - live
        extras = live - titles
        if invalid:
            return (
                "DATA_GAP",
                "WA 現行登記查無完整 LIVE 邊界，未通過 " + ", ".join(sorted(invalid)) + "。",
                "查核現行礦權證明、讓與或重編號。",
            )
        if unbound:
            return (
                "DATA_GAP",
                "已確認邊界，原件不能將 " + ", ".join(sorted(unbound)) + " 逐一綁至本案或指定礦床。",
                "取得同範圍的完整礦權明細。",
            )
        if extras or any(t not in live for t in details["wa"]["additional_issuer_mentions"]):
            return (
                "DATA_GAP",
                "原件另列其他權號，僅部分仍有 LIVE 界線，無法確認本案現行完整清單。",
                "查核完整權號變更與現行持有清單。",
            )
        return None, "已核對 WA 現行礦權和兩版官方圖資，依 G-15 計算礦權代表點。", "僅供展示。"
    if invalid:
        return (
            "DATA_GAP",
            "現行政府登記中缺少符合時點、狀態及完整邊界的 " + ", ".join(sorted(invalid)) + "。",
            "核對續期、轉讓或新權號。",
        )
    if unbound:
        return (
            "DATA_GAP",
            "已取得界線，原文沒有把 " + ", ".join(sorted(unbound)) + " 完整綁至登記專案範圍。",
            "補專案範圍與權號清單的同版證明。",
        )
    if len(titles) > 1 and len({a["sha256"] for a in x["linked"].values()}) != 1:
        return "DATA_GAP", "多權號尚無同版原件完整列出。", "取得同版、同範圍的礦權明細。"
    return (
        None,
        "已核對現行礦權及同範圍原件，依 G-15 計算供展示的礦權代表點。",
        "僅供展示，取得可核對礦址後優先採用礦址。",
    )


def run():
    started = monotonic()
    ids = {p for p, c in z.keys("geo")}
    acq = read(base / "acquisition.json")
    sha = acq["government_receipt"]
    options, meta = coordinate_matches(sha, store, routes(), z.board, z.registry, z.board["cutoff"], ids, {})
    states = read(base / "states.json") | read(base / "expanded.json")
    reports, n_nt, n_sa = native_reports(states)
    scopes = read(base / "verified-groups.json")
    wa = wa_screens(states, scopes, options)
    native = read(base / "native.json")
    dispositions = []
    gains = []
    for p, x in scopes.items():
        rows = [r for r in native.get(x["region"], []) if r["licence"] in x["titles"]]
        sites = options.get((p, "coordinates"), [])
        details = dict(
            reports[p],
            government_sha256=sha,
            site_review=meta[p],
            official_site_candidates=sites,
            title_scope={k: v for k, v in x.items() if k != "schedules"},
            recovered_schedule_rows=len(x["schedules"]),
            official_registers=rows,
            rule="G-15, government-title-editions-v1, census-government-layer-requery-v1",
        )
        if p in wa:
            details["wa"] = wa[p]
        category, why, action = determine(p, x, rows, details, sites)
        if not category:
            gain = reviewed(p, x) if x["region"] == "WA" else deposit(p, x, details, evidence_rows(rows))
            if x["region"] == "WA" and not gain:
                raise ValueError("unresolved WA title identity: " + p)
            if gain and x["region"] != "WA":
                why = "官方礦床點角色、原件名稱、礦權包含及座標系均已核對。"
                action = "供 Census 展示，精度單位待確認。"
            if not gain:
                gain = representative(p, x, rows)
            gains.append(gain)
            print(z.registry[p].name[:18], gain["entry"]["scope"], gain["entry"]["value"], flush=True)
        dispositions.append(
            dict(
                project_id=p, column_id="coordinates", category=category, reason=why, next=action, evidence=details
            )
        )
    assert ids == set(scopes)
    save("gains.json", gains)
    save("dispositions.json", dispositions)
    papers = {s: n for x in scopes.values() for s, n in x["originals"].items()}
    sites = sum(g["entry"]["geometry_role"] == "GOVERNMENT_SITE_POINT" for g in gains)
    stats = dict(
        keys=len(ids),
        gain=len(gains),
        official_sites=sites,
        representatives=len(gains) - sites,
        jurisdictions=dict(Counter(scopes[g["project_id"]]["region"] for g in gains)),
        ocr_values=0,
        blocked=dict(Counter(x["category"] for x in dispositions if x["category"])),
        government_sha256=sha,
        layers=[
            dict(name=x["layer"], status=x["status"], features=x.get("feature_count"))
            for x in read(base / "government.json")["layers"]
        ],
        multi_site_ambiguities=len(options),
        issuer_pdfs=len(papers),
        issuer_pages=sum(papers.values()),
        NT_occurrences=n_nt,
        SA_deposits=n_sa,
        register_polygons=sum(map(len, native.values())),
        acquisition_seconds=acq["seconds"],
        projection_seconds=monotonic() - started,
        projection_rss_kb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    save("metrics.json", stats)
    print(stats)


if __name__ == "__main__":
    run()
