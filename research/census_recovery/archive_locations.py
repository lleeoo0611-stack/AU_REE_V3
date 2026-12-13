"""Rejoin official site and project identities to the same publisher's resource and deposit anchors."""

from collections import defaultdict
from pathlib import Path
from dataclasses import asdict
from hashlib import sha256
from types import SimpleNamespace
from urllib.parse import urlencode
from time import monotonic
import json, os, re, resource

from au_ree_v3 import official_geography as og, geography as gis
from au_ree_v3.sources import (
    ContentStore,
    fetch_public,
    public_response_record,
    capture_edition,
    HttpResult,
    validate_capture_proof,
    source_json_bytes,
)
from au_ree_v3.census_display_standard import entry, evidence_for
from au_ree_v3.contracts import canonical_json
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from geo_scope import aliases
from geo_register import settings, titlelist
from geo_fetch import base, read
import inputs as z

root = Path(os.environ["U"])
out = root / "locations"
store = ContentStore(root / "cas")
WA = "WA_MINEDEX"
URL = "https://services.slip.wa.gov.au/public/rest/services/SLIP_Public_Services/Industry_and_Mining/MapServer/0"


def acquire():
    names = next(r for r in read(base / "government.json")["layers"] if r["layer"] == "WA")
    query = dict(
        f="json",
        where="(" + names["query_parameters"]["where"] + ") AND site_type_ IN ('Deposit','Mine')",
        outFields="*",
        outSR=7844,
        returnGeometry="true",
    )
    urls = {"point_responses": URL + "/query?" + urlencode(query), "publisher_metadata": URL + "?f=json"}
    path = out / "responses.json"
    if path.exists():
        responses = read(path)
        if {k: r["requested_url"] for k, r in responses.items()} != urls:
            raise ValueError("MINEDEX query differs from recorded public response")
        return responses
    result = {}
    for k, url in urls.items():
        event = fetch_public(url, "GET", 35, 12_000_000, allow_redirects=False)
        rec = public_response_record(event, store)
        result[k] = dict(requested_url=url, **rec)
        print(k, rec["status"], rec.get("bytes"), flush=True)
    z.save(path, result)
    return result


def government(ids):
    pins = {}
    for k, r in acquire().items():
        if r["status"] != "FETCHED" or r["http_status"] != 200 or r["requested_url"] != r["final_url"]:
            raise ValueError("Missing or redirected MINEDEX response")
        seed = dict(
            url=r["requested_url"],
            source_key=WA,
            project_ids=ids,
            publisher="services.slip.wa.gov.au",
            source_keys=[WA],
            historical_sha256=[],
            references=[],
        )
        response = HttpResult(
            **{
                f: r.get(f)
                for f in ("status", "final_url", "at", "http_status", "response_mime", "headers")
            },
            payload=store.read(r["sha256"]),
        )
        receipt, ed = capture_edition(seed, response, store, settings, defaultdict(list), defaultdict(list))
        if not ed:
            raise ValueError(receipt)
        pins[k] = {WA: dict(source_sha256=r["sha256"], receipt_sha256=receipt["receipt_sha256"])}
    return pins


def issuer_source(h, p):
    for e in z.survey.editions[h]:
        if p not in e["project_ids"] or e["temporal_decision"]["status"] != "ELIGIBLE":
            continue
        capture = e["receipt_sha256"]
        try:
            proof = validate_capture_proof(store, capture, h, settings.timezone)
        except (ValueError, OSError):
            continue
        r = json.loads(store.read(capture))
        if p not in r["project_ids"] or r["kind"] != "pdf":
            continue
        return dict(
            edition_id=sha256(source_json_bytes([r["requested_url"], h])).hexdigest(),
            sha256=h,
            receipt_sha256=capture,
            source_key=r["source_key"],
            project_ids=r["project_ids"],
            kind=r["kind"],
            bytes=r["bytes"],
            url=r["requested_url"],
            final_url=r["final_url"],
            acquired_at=r["acquired_at"],
            event_acquired_at=r["acquired_at"],
            reacquired_at=None,
            temporal_evidence=[asdict(proof)],
            publication_date=None,
            integrity="EXACT_SHA",
        )


def clean(text):
    return re.split(r"\s+(?:/|Heavy Rare Earths?|Rare Earths?|REE|Project)\b| / ", text, flags=re.I)[
        0
    ].strip()


def markers(p, a):
    project = z.registry[p]
    left, _, scope = project.name.partition(" — ")
    if scope and not scope.endswith(" resource scope"):
        return
    name = clean(left)
    target = scope.removesuffix(" resource scope") if scope else name
    parent = clean(a["proj_title"])
    site = clean(a["site_title"])
    if not parent or not site or not a["proj_code"] or "REE" not in a["site_commo"].split(", "):
        return
    if any(a[k] != "Public" for k in ("confidenti", "point_conf")):
        return
    if site.casefold() == target.casefold() and (parent.casefold() == name.casefold() or not scope):
        return parent, site, None
    # A uniquely identified constituent deposit may be named separately from the district.
    # The issuer must explicitly place the sub-site inside that district.
    if (
        not scope
        and parent.casefold() == name.casefold()
        and a["site_title"].endswith(" / " + project.developer)
    ):
        return parent, site, project.developer


def matching_lines(text, parent, site, role, district_issuer):
    lines = [" ".join(line.split()) for line in text.splitlines()]
    tokens = " ".join(text.split())
    lines = [l for l in lines if len(l) > 18 and tokens.count(l) == 1]
    parent_re = r"\b" + re.escape(parent) + r"\b"
    if district_issuer:
        # A shortened district name is only usable with the registry developer and full
        # district name in both the government site record and project register.
        if not re.search(r"\b" + re.escape(district_issuer) + r"\b", tokens, re.I):
            return
        prefix, _, suffix = parent.partition(" ")
        if len(suffix) >= 5:
            parent_re = rf"\b(?:{re.escape(prefix)} )?{re.escape(suffix)}\b"
    site_re = r"\b" + re.escape(site) + r"\b"
    primary = [line for line in lines if re.search(parent_re, line, re.I)]
    secondary = [
        line
        for line in lines
        if re.search(site_re, line, re.I)
        and re.search(r"\b(?:deposit|mine|resource|MRE|project|REE|rare earths?|mining)\b", line, re.I)
    ]
    if role == "Mine":
        secondary = [
            l
            for l in secondary
            if re.search(r"\b(?:open pit mining|mine design|mine site)\b", l, re.I) and "...." not in l
        ]
    if not primary or not secondary:
        return
    for quote in secondary:
        if district_issuer and not re.search(
            site_re + r".*(?:within|forms part of) .*" + parent_re, quote, re.I
        ):
            continue
        for anchor in primary:
            if anchor != quote:
                yield anchor, quote


def link(p, x, names, manifest, role):
    parent, site, district_issuer = names
    for h in x:
        source = issuer_source(h, p)
        if not source:
            continue
        for n, body in enumerate(z.survey.pages(h), 1):
            if not re.search(r"rare earth|\b(?:REE|TREO)\b", body, re.I):
                continue
            for anchor, quote in matching_lines(body, parent, site, role, district_issuer):
                manifest[h] = source
                return dict(
                    source_sha256=h,
                    page=n,
                    project_quote=anchor,
                    distinctive_subsite_quote=quote,
                    same_site_marker=site,
                )


def evaluate(scopes):
    ids = sorted(p for p, x in scopes.items() if x["region"] == "WA")
    pins = government(ids)
    data = json.loads(store.read(pins["point_responses"][WA]["source_sha256"]))
    manifest = {}
    cases = []
    for p in ids:
        for feature in data["features"]:
            a = feature["attributes"]
            names = markers(p, a)
            if names and (anchor := link(p, scopes[p]["originals"], names, manifest, a["site_type_"])):
                cases.append(
                    dict(
                        project_id=p,
                        dataset=WA,
                        native_id=a["site_code"],
                        native_project_id=a["proj_code"],
                        expected_commodity_token="REE",
                        issuer_point_link=anchor,
                    )
                )
    proposed = sorted({c["project_id"] for c in cases})
    if not cases:
        raise ValueError("No verifiable issuer/site links in the fixed corpus")
    inputs = dict(
        cutoff=z.board["cutoff"], timezone=settings.timezone.key, editions=list(manifest.values())
    )
    digest = store.put(canonical_json(inputs).encode())
    cohort = sha256(canonical_json(proposed).encode()).hexdigest()
    spec = dict(
        schema=og.GOVERNMENT_POINT_SCOPE,
        cutoff=inputs["cutoff"],
        timezone=inputs["timezone"],
        source_manifest_sha256=digest,
        fixed_cohort_sha256=cohort,
        fixed_project_ids=proposed,
        cases=cases,
        **pins,
    )
    path = out / "bindings.json"
    z.save(path, spec)
    fingerprint = store.put(path.read_bytes())
    audit = og.review_government_dataset_points(
        path, inputs, digest, store.root, SimpleNamespace(projects=list(z.registry.values())), fingerprint
    )
    z.save(out / "review.json", audit)
    return audit, pins


def archive_titles(scopes, editions):
    """Screen the additional corpus once. Unknown project links remain discovery-only."""
    survey = CensusSourceSurvey(editions, store.root)
    terms = {}
    index = {p: dict(paired={}, title_rows=[]) for p in scopes}
    for p in scopes:
        project = z.registry[p]
        names = set(aliases(p)) | {clean(project.name.partition(" — ")[0])}
        for term in names:
            if len(term) >= 4:
                terms.setdefault(term.casefold(), set()).add(p)
    matcher = re.compile(
        r"(?<!\w)(?:"
        + "|".join(re.escape(s) for s in sorted(terms, key=lambda a: (-len(a), a)))
        + r")(?!\w)",
        re.I,
    )
    docs = {}
    for h, rows in sorted(survey.editions.items()):
        owners = {p for r in rows for p in r["project_ids"] if p in scopes}
        pages = survey.pages(h)
        docs[h] = len(pages)
        for p in owners:
            index[p]["paired"][h] = len(pages)
        for n, text in enumerate(pages, 1):
            if not matcher.search(text):
                continue
            for line in text.splitlines():
                markers = {m[0].casefold() for m in matcher.finditer(line)}
                for term in sorted(markers):
                    for p in sorted(terms[term]):
                        extract = gis.quoted_title_ids if scopes[p]["region"] == "WA" else titlelist
                        titles = sorted(extract(line))
                        if not titles:
                            continue
                        index[p]["title_rows"].append(
                            dict(
                                sha256=h,
                                page=n,
                                titles=titles,
                                marker=term,
                                quote=" ".join(line.split()),
                                issuer_project_link=p in owners,
                            )
                        )
    return index, docs


def proposed(p, point, log):
    parts = og.government_point_cells({"selected": {p: point}})
    both = []
    for field in ("latitude", "longitude"):
        cell = parts[p, field] | dict(project_id=p, column_id=field)
        og.validate_government_point_cell(cell)
        both.append(cell)
    ev = evidence_for(both[0], {})
    ev["quote"] = point["project_link"]["anchors"][1]["quote"]
    ev["metadata"].update(
        mcda_eligible=False,
        display_only=True,
        issuer_receipt_sha256=log["issuer_receipt_sha256"],
        project_site=log["native"],
        alternatives=log["other_authorities"],
        accuracy="Native precision only, positional accuracy unknown",
        temporal_decision_id=point["temporal_decision"]["decision_id"],
    )
    value = [a["value"] for a in both]
    e = entry(
        ", ".join(value),
        "VERIFIED_GEOGRAPHY",
        ev,
        badges=["LOCATION_METHOD"],
        geometry_role="GOVERNMENT_SITE_POINT",
        coordinates=value,
        scope=point["native_name"],
        raw_value=", ".join(a["raw_value"] for a in both),
        unit="degrees",
        datum="WGS84",
        basis=point["native_role"],
    )
    text = (
        "西澳 MINEDEX "
        + point["dataset_version_date"]
        + " 版 "
        + point["native_id"]
        + " "
        + point["native_name"]
    )
    text += "。已核對政府專案及礦址編號與發行人同頁原文。顯示此礦址，並非全案中心，不進 MCDA。"
    return dict(project_id=p, column_id="coordinates", method="geo", entry=e, note=text)


def run():
    start = monotonic()
    prior = z.read("docs/research/census_candidate_r344.json.gz")
    ids = {
        r["project_id"]
        for r in prior["projects"]
        if r["cells"]["coordinates"]["status"] not in ("PRESENT", "NOT_APPLICABLE")
    }
    scopes = {p: x for p, x in read(base / "verified-groups.json").items() if p in ids}
    if set(scopes) != ids:
        raise ValueError("missing location scope")
    previous = {r["project_id"]: r for r in read(Path(os.environ["T"]) / "geo/findings.json")}
    old = {
        r["project_id"]: r["evidence"]
        for r in z.read("docs/research/census_evidence_r343.json.gz")["dispositions"]
        if r["project_id"] in ids and r["column_id"] == "coordinates"
    }
    audit, pins = evaluate(scopes)
    records = json.loads(store.read(pins["point_responses"][WA]["source_sha256"]))["features"]
    features = {r["attributes"]["site_code"]: r["attributes"] for r in records}
    manifest = json.loads(store.read(audit["issuer_source_manifest_sha256"]))
    captured = {e["sha256"]: e["receipt_sha256"] for e in manifest["editions"]}
    from archive_inventory import verified_documents

    all_editions = list(verified_documents().values())
    index, docs = archive_titles(scopes, all_editions)
    hits = []
    findings = []
    for p, x in sorted(scopes.items()):
        alternatives = [
            dict(
                source_sha256=q["entry"]["evidence"]["sha256"],
                locator=q["locator"],
                value=q["candidate_value"],
                quote=q["entry"]["evidence"]["quote"],
            )
            for q in old[p]["official_site_candidates"]
            if "ga.gov.au" in q["entry"]["evidence"]["url"]
        ]
        log = dict(region=x["region"], rule=og.GOVERNMENT_POINT_SCOPE, **index[p])
        if x["region"] == "WA":
            log.update(
                official_layer=pins,
                other_authorities=alternatives,
                candidate_sites=[a["site_code"] for a in features.values() if markers(p, a)],
                scope_check="Native site and project codes + two issuer anchors on one page. GA project-only points lack the native site ID.",
            )
        reason = previous[p]["reason"]
        if p in audit["selected"]:
            point = audit["selected"][p]
            log.update(
                native=features[point["native_id"]],
                issuer_receipt_sha256=captured[point["project_link"]["source_sha256"]],
            )
            g = proposed(p, point, log)
            hits.append(g)
            reason = g["note"]
        findings.append(dict(project_id=p, column_id="coordinates", reason=reason, evidence=log))
    stats = dict(
        rechecked=len(findings),
        gains=len(hits),
        official_records=len(records),
        pins=pins,
        archived_pdfs=len(docs),
        archived_pages=sum(docs.values()),
        archive_title_rows=sum(len(x["title_rows"]) for x in index.values()),
        archive_manifest_sha256=store.put(canonical_json(docs).encode()),
        binding_sha256=audit["binding_sha256"],
        source_manifest_sha256=audit["issuer_source_manifest_sha256"],
        elapsed_s=monotonic() - start,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    z.save(out / "gains.json", hits)
    z.save(out / "findings.json", findings)
    z.save(out / "metrics.json", stats)
    print(stats)


if __name__ == "__main__":
    with using_pdf_parse_cache(root / "views"):
        run()
