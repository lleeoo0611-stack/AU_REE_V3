"""Check directly named official rights and issuer statements, without spatial inference."""

import json
import re
import resource
from dataclasses import asdict
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from time import monotonic

import inputs as z
from archive_locations import clean, root, settings, store
from descriptive_run import FIELD_RULES, as_entry, proof_day
from geo_boundaries import with_query
from geo_fetch import base, read

from au_ree_v3 import geography as gis
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.contracts.temporal import evaluate_temporal
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.sources import (
    HttpResult,
    capture_edition,
    fetch_public,
    public_response_record,
    validate_capture_proof,
)

out = root / "titles"
doc = z.read("docs/research/census_candidate_r344.json.gz")
pending = {
    r["project_id"]: z.registry[r["project_id"]]
    for r in doc["projects"]
    if r["cells"]["tenements"]["status"] not in ("PRESENT", "NOT_APPLICABLE")
}


def fetch(item):
    name, url = item
    path = out / (name + ".json")
    if path.exists():
        row = read(path)
        if row["requested_url"] != url:
            raise ValueError("Archived request differs")
        return name, row
    reply = fetch_public(url, "GET", 28, 12000000, allow_redirects=False)
    row = dict(requested_url=url, **public_response_record(reply, store))
    z.save(path, row)
    return name, row


def names(project):
    root, _, sub = project.name.partition(" — ")
    return sub.removesuffix(" resource scope") if sub.endswith(" resource scope") else clean(root)


def native_points():
    pin = read(root / "locations/metrics.json")["pins"]["point_responses"]["WA_MINEDEX"]
    features = json.loads(store.read(pin["source_sha256"]))["features"]
    return {
        p: [f["attributes"] for f in features if clean(f["attributes"]["site_title"]) == names(project)]
        for p, project in pending.items()
        if project.state == "西澳大利亞州"
    }


def rights_queries(titles):
    wa = read(base / "states.json")["WA_TITLES_0"]["requested_url"]
    sa = read(base / "sa-boundaries.json")["SA_EL"]["requested_url"]
    requests = {}
    for p, x in pending.items():
        name = names(x)
        developer = re.split(r"\b(?:Pty|Ltd|Limited)\b", x.developer, flags=re.I)[0].strip()
        if not developer or any("'" in literal for literal in (developer, name)):
            raise ValueError("Expected unquoted project registry literals")
        if x.state == "西澳大利亞州":
            clause = "UPPER(holder1) LIKE '%" + developer.upper() + "%'"
            requests[p] = with_query(wa, where=clause, outFields="*", returnGeometry="false")
        else:
            clause = " OR ".join(
                k + " ILIKE '%" + v + "%'"
                for k, v in [("location", name), ("licencees", developer), ("operators", developer)]
            )
            requests[p] = with_query(sa, CQL_FILTER=clause)
    for rows in native_points().values():
        for f in rows:
            if not f["web_link"].startswith("https://minedex.dmirs.wa.gov.au/Web/common/"):
                raise ValueError("Unexpected site authority")
            requests[f["site_code"]] = f["web_link"]
    if titles:
        clause = "fmt_tenid IN (" + ",".join("'" + v + "'" for v in sorted(titles)) + ")"
        requests["disputed"] = with_query(wa, where=clause, outFields="*", returnGeometry="false")
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(fetch, requests.items()))


def title_clauses():
    from archive_inventory import verified_documents

    docs = list(verified_documents().values())
    survey = CensusSourceSurvey(docs, store.root)
    results = defaultdict(list)
    for r in docs:
        h = r["sha256"]
        for n, page in enumerate(survey.pages(h), 1):
            if "situated within" not in page.lower():
                continue
            for p, x in pending.items():
                name = names(x)
                for line in page.splitlines():
                    quote = " ".join(line.split())
                    if not re.search(
                        r"\b" + re.escape(name) + r" project is situated within\b", quote, re.I
                    ):
                        continue
                    ids = gis.quoted_title_ids(re.sub(r"\bEL(?=\d{2}/)", "E", quote))
                    for t in sorted(ids):
                        results[p].append(dict(sha256=h, page=n, quote=quote, title=t))
    return results


def day(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat()


def verified(row, ids, store=store, *, source_key="WA_TITLES", edition_lookup=None, cutoff=None):
    url = row["requested_url"]
    if not url.startswith("https://services.slip.wa.gov.au/") or row["final_url"] != url:
        raise ValueError(url)
    seed = dict(
        url=url,
        source_key=source_key,
        project_ids=sorted(ids),
        publisher="services.slip.wa.gov.au",
        source_keys=[source_key],
        historical_sha256=[],
        references=[],
    )
    payload = store.read(row["sha256"])
    d = json.loads(payload)
    if d.get("error") or d.get("exceededTransferLimit"):
        raise ValueError("Incomplete title register")
    reply = HttpResult(
        **{k: row.get(k) for k in ("status", "final_url", "at", "http_status", "response_mime", "headers")},
        payload=payload,
    )
    receipt, ed = capture_edition(seed, reply, store, settings, defaultdict(list), defaultdict(list))
    proof = validate_capture_proof(store, receipt["receipt_sha256"], row["sha256"], settings.timezone)
    records = []
    for f in d["features"]:
        a = f["attributes"]
        stamp = day(a.get("extract_da") or a["extract_date"])
        extra = ()
        if edition_lookup:
            historical = edition_lookup(url, row["sha256"], a)
            if historical is None:
                continue
            extra = (historical,)
        decision = evaluate_temporal(
            source_sha256=row["sha256"],
            cutoff=cutoff or doc["cutoff"],
            acquired_at=row["at"],
            effective_date=stamp,
            evidence=(proof, *extra),
        )
        if decision.status != "ELIGIBLE":
            raise ValueError("Register edition ineligible")
        records.append(
            (
                f,
                dict(
                    source_sha256=row["sha256"],
                    receipt_sha256=receipt["receipt_sha256"],
                    source_url=url,
                    dataset_version_date=stamp,
                    **({"edition_witness": asdict(historical)} if extra else {}),
                    temporal_decision=decision.to_dict(),
                ),
            )
        )
    return records


def disputed(p, cols, source, suffix):
    """Two conflicting printed references need both live and historical state checks."""
    if not source or len({r["title"] for r in cols}) < 2:
        return
    clause = " OR ".join("fmt_tenid LIKE '" + i["title"] + "%'" for i in cols)
    wa = read(base / "states.json")["WA_TITLES_0"]["requested_url"]
    url = with_query(wa, where=clause, outFields="*", returnGeometry="false")
    registry = {}
    for tag, address in [("title_variants", url), ("historic", url.replace("/3/query", "/15/query"))]:
        _, row = fetch((tag + suffix, address))
        for feature, edition in verified(row, [p]):
            a = feature["attributes"]
            k = a["fmt_tenid"]
            if k in registry:
                raise ValueError("Ambiguous licence")
            registry[k] = dict(
                edition,
                properties={
                    k: v
                    for k, v in a.items()
                    if k
                    in [
                        "fmt_tenid",
                        "holder1",
                        "holdername",
                        "tenstatus",
                        "grantdate",
                        "enddate",
                        "deathreason",
                        "tenid",
                    ]
                },
            )
    clock = proof_day(source["temporal_decision"])
    date = clock["published_at"]
    if not date or {x["title"] for x in cols} != set(registry) or len({x["sha256"] for x in cols}) != 1:
        return
    pages = CensusSourceSurvey([source], store.root).pages(source["sha256"])
    dev = pending[p].developer
    cleantext = " ".join(pages[0].split())
    if (
        dev.lower() not in cleantext.lower()
        or not re.search(r"\b" + re.escape(names(pending[p])) + r"\b", cleantext, re.I)
        or not re.search(r"\b(?:rare earths?|REE)\b", cleantext, re.I)
    ):
        return
    valid = []
    for witness in cols:
        a = registry[witness["title"]]["properties"]
        if (
            a["tenstatus"] == "Dead"
            and a.get("deathreason") == "Withdrawn"
            and a["grantdate"] > a["enddate"]
            and dev.upper() not in a["holdername"]
        ):
            continue
        if not (
            a["tenstatus"] == "LIVE"
            and dev.upper() in a["holder1"]
            and day(a["grantdate"]) <= date <= doc["cutoff"] <= day(a["enddate"])
        ):
            return
        valid.append(witness)
    if len(valid) != 1:
        return
    w = valid[0]
    note = "原報同案權號互異。WA 在冊資料顯示符合發行人及公告日已授予者唯一，另號屬他人且未獲授予即撤回。只列原報礦權。"
    value = w["title"].replace(" ", "")
    item = dict(
        value=value,
        sha256=w["sha256"],
        url=source["final_url"],
        receipt=source["receipt_sha256"],
        page=w["page"],
        quote=w["quote"],
        locator=f"PDF page {w['page']}, native title clause",
        role="SAME_PROJECT_TITLE_CLAUSE",
        note=note,
        rule_id=FIELD_RULES["tenements"],
        source_date=date,
        metadata=dict(
            alternatives=cols,
            register=registry,
            issuer_cover=cleantext[:550],
            native_registered_title=w["title"],
        ),
        **clock,
    )
    return dict(
        project_id=p, column_id="tenements", method="geo", entry=as_entry(p, "tenements", item), note=note
    )


def run():
    start = monotonic()
    cols = title_clauses()
    events = rights_queries({i["title"] for rows in cols.values() for i in rows})
    from archive_inventory import verified_documents

    docs = verified_documents()
    found = []
    results = []
    for p, x in pending.items():
        choices = cols.get(p, [])
        match = (
            disputed(p, choices, docs[choices[0]["sha256"]], "" if len(cols) == 1 else "-" + p)
            if choices
            else None
        )
        if match:
            found.append(match)
        rec = events[p]
        data = json.loads(store.read(rec["sha256"]))
        count = len(data["features"])
        if data.get("exceededTransferLimit") or data.get("error"):
            raise ValueError(p)
        points = native_points().get(p, [])
        review = dict(
            issuer_clauses=cols.get(p, []),
            register=rec,
            returned_features=count,
            government_sites=[
                dict(
                    native_project=a["proj_code"],
                    native_site=a["site_code"],
                    response=events[a["site_code"]],
                )
                for a in points
            ],
        )
        if match and p == match["project_id"]:
            reason = match["note"]
        elif points:
            for a in points:
                event = events[a["site_code"]]
                body = store.read(event["sha256"])
                if b"<title>MINEDEX</title>" not in body or any(
                    v.encode() in body for v in (a["proj_code"], a["site_code"], x.developer)
                ):
                    raise ValueError("Site evidence changed. Recheck direct project links")
            review["rights"] = [a["attributes"]["fmt_tenid"] for a in data["features"]]
            reason = (
                "官方點位頁只傳回網站框架。持有人名下有 "
                + "、".join(review["rights"])
                + "，登記未列專案或點位代碼，不以位置套疊指認。"
            )
        elif not count:
            reason = "官方現行權利資料以登記公司名稱查詢未回傳相符項，需另查子公司及歷史持有證據。"
        else:
            reason = f"官方登記查到 {count} 筆相關權號，未具同案專屬連結，不以公司多案明細推定。"
            review["locations"] = [
                f["properties"]["location"] for f in data["features"] if "properties" in f
            ]
        results.append(dict(project_id=p, column_id="tenements", reason=reason, evidence=review))
    z.save(out / "findings.json", results)
    z.save(out / "gains.json", found)
    z.save(
        out / "metrics.json",
        dict(
            rechecked=len(results),
            gains=len(found),
            requests=len(events) + 2 * sum(len({r["title"] for r in rows}) >= 2 for rows in cols.values()),
            elapsed_s=monotonic() - start,
            peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        ),
    )


if __name__ == "__main__":
    with using_pdf_parse_cache(root / "views"):
        run()
