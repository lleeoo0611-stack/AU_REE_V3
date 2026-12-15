"""Verify official title edition, legal identity, currency and source polygons for G-15."""

from collections import defaultdict
from datetime import date, datetime
from io import BytesIO
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit, parse_qs
import json
import re

from au_ree_v3.contracts import canonical_json
from au_ree_v3.sources import HttpResult, capture_edition, validate_capture_proof
from au_ree_v3 import government_title_editions as g
from au_ree_v3.census_government_requery import STATE_PREFIXES
from geo_fetch import base, read, save, store
import inputs as z

settings = SimpleNamespace(timezone=ZoneInfo("Asia/Taipei"), research_cutoff=date.fromisoformat(z.board["cutoff"]))


def sealed_records():
    rows = read(base / "boundaries.json") | read(base / "sa-boundaries.json")
    if (base / "related.json").exists():
        rows.update(read(base / "related.json"))
    if (base / "expanded.json").exists():
        rows["VIC"] = read(base / "expanded.json")["VIC"]
    events = []
    for key, x in rows.items():
        if key == "SA" or not x.get("sha256") or x["status"] != "FETCHED":
            continue
        url = x["requested_url"]
        ids = [p for p, c in z.keys("geo") if STATE_PREFIXES[z.registry[p].state] == key.split("_")[0]]
        seed = dict(
            url=url,
            source_key=key,
            project_ids=ids,
            publisher=urlsplit(url).hostname,
            source_keys=[key],
            historical_sha256=[],
            references=[],
        )
        reply = HttpResult(
            **{k: x.get(k) for k in ("status", "final_url", "at", "http_status", "response_mime", "headers")},
            payload=store.read(x["sha256"]),
        )
        receipt, edition = capture_edition(seed, reply, store, settings, defaultdict(list), defaultdict(list))
        if edition:
            events.append(
                dict(
                    key=key,
                    url=url,
                    sha256=x["sha256"],
                    completed_at=x["at"],
                    receipt_sha256=receipt["receipt_sha256"],
                    response_mime=x["response_mime"],
                    http_status=x["http_status"],
                    bytes=x["bytes"],
                )
            )
    sha = store.put(canonical_json(dict(requests=events)).encode())
    save("boundary-journal.json", dict(requests=events, sha256=sha))
    return json.loads(store.read(sha)) | dict(sha256=sha)


def edition(event, freeze, store=store, *, settings=settings):
    key = event["key"]
    digest = event["sha256"]
    if key.startswith("SA_"):
        pin = event["receipt_sha256"]
        proof = validate_capture_proof(store, pin, digest, settings.timezone)
        receipt = json.loads(store.read(pin))
        url = urlsplit(event["url"])
        query = parse_qs(url.query)
        if (
            url.scheme != "https"
            or url.netloc != "services.sarig.sa.gov.au"
            or url.path != "/vector/mineral_tenements/wfs"
            or query["request"] != ["GetFeature"]
            or not query["typeName"][0].startswith("mineral_tenements:")
            or receipt["requested_url"] != receipt["final_url"]
            or receipt["final_url"] != event["url"]
        ):
            raise ValueError("SARIG title request unverified")
        payload = store.read(digest)
        headers, mode = g.recorded_headers(event, payload)
        record = dict(
            source_sha256=digest,
            source_url=event["url"],
            source_capture_sha256=pin,
            http_status=200,
            response_headers=headers,
            header_recording_mode=mode,
            acquired_at=event["completed_at"],
            acquisition_freeze_sha256=freeze["sha256"],
        )
        if json.loads(payload).get("datasetEditionDate"):
            raise ValueError("SARIG edition date requires explicit publisher evidence")
    else:
        payload, proof, record = g.bind_register_capture(
            key, dict(event, source_sha256=digest), freeze, store, settings
        )
    day, basis, decision = g.edition_date(record, payload, key, proof, settings)
    return (
        payload,
        day,
        dict(
            record, dataset_version_date=day.isoformat(), edition_basis=basis, temporal_decision=decision.to_dict()
        ),
    )


def titlelist(text):
    ids = set()
    for prefix, number, suffix in re.findall(r"\b(EL|EPM|MIN|RL|ML|MC|MPL)\s*(\d+)(?:/(\d+))?\b", text, re.I):
        if suffix and len(suffix) >= len(number):
            continue
        ids.add(g.title_identity(prefix + number))
        if suffix:
            ids.add(g.title_identity(prefix + number[: -len(suffix)] + suffix))
    return sorted(ids)


def nt_groups(payload, titles, day, *, historical=False, active_titles=()):
    groups = g.nt_groups(payload, titles)
    live = {t: g.live_holders(rows, day)[0] for t, rows in groups.items()}
    with ZipFile(BytesIO(payload)) as archive, archive.open(g.NT_MEMBER) as handle:
        tag = g.NT_TAG
        position = 0
        for _, node in ET.iterparse(handle, events=("end",)):
            if node.tag != tag + "Placemark":
                continue
            position += 1
            props = {v.attrib["name"]: v.text for v in node.iter(tag + "SimpleData")}
            title = props.get("TITLEID")
            match = next(
                (e for e in live.get(title, ()) if e.locator.endswith("UNIQ_ID=" + props["UNIQ_ID"])), None
            )
            closed = historical and title not in active_titles
            if closed:
                schema = next(node.iter(tag + "SchemaData")).attrib["schemaUrl"] if title in groups else ""
                match = g.ceased_nt_title(props, schema, position, day) if len(groups.get(title, ())) == 1 else None
            if match and (closed or (props["STATUS"] == "Current" and props["HLD_TYPE"] == "Holder")):
                shapes = []
                for polygon in node.iter(tag + "Polygon"):
                    rings = []
                    for coords in polygon.iter(tag + "coordinates"):
                        rings.append([list(map(float, w.split(",")[:2])) for w in coords.text.split()])
                    shapes.append(rings)
                if shapes and (not historical or all(
                        rings and all(len(ring) >= 4 and ring[0] == ring[-1] for ring in rings) for rings in shapes)):
                    yield (
                        title,
                        match.locator,
                        "EPSG:4326",
                        dict(type="MultiPolygon", coordinates=shapes),
                        dict(
                            title=title,
                            status=props["STATUS"],
                            grant=match.grant.isoformat(),
                            **{("ceased" if closed else "expiry"): match.expiry.isoformat()},
                            holder=match.party,
                            **({"interest_pct": str(match.interest)} if title in active_titles else {}),
                            native_id=props["UNIQ_ID"],
                        ),
                    )
            node.clear()


def dated(attrs, day, start, end):
    return date.fromisoformat(attrs[start][:10]) <= day and (
        not attrs.get(end) or day <= date.fromisoformat(attrs[end][:10])
    )


def active_wfs(key, f, day):
    a = f["properties"]
    if key == "VIC":
        if (
            a.get("statusldsc") != "Currently Active"
            or a.get("active") != "Current"
            or not a["own_name"]
            or not dated(a, day, "grantl_dt", "expl_dt")
        ):
            return
        names = ("tno", "statusldsc", "own_name", "grantl_dt", "expl_dt", "type")
    elif key.startswith("SA_"):
        if (
            a["tenement_status"] != "Active"
            or a["tenement_type"] != key[3:]
            or a.get("surrender_date")
            or a.get("tenement_surrender_date")
            or not (a.get("licencees") or a.get("tenement_holders"))
        ):
            return
        dates = (
            ("tenement_start_date", "tenement_expiry_date")
            if a.get("tenement_start_date")
            else ("registration_grant_date", "expiry_date")
        )
        if not dated(a, day, *dates):
            return
        names = ("tenement_label", "tenement_status", "licencees", "tenement_holders", *dates)
    else:
        row = g.nsw_holder(f)
        if not g.live_holders([row], day)[0]:
            return
        names = ("title", "holder", "grant_date", "expiry_date")
    return g.title_identity(a[names[0]]), {n: a[n] for n in names if n in a}


def features(key, payload, day, titles):
    if key == "NT":
        yield from nt_groups(payload, titles, day)
        return
    data = json.loads(payload)
    if data.get("error") or data.get("exceededTransferLimit"):
        raise ValueError("incomplete title retrieval")
    if key == "QLD":
        if data["spatialReference"]["wkid"] != 4326 or data["geometryType"] != "esriGeometryPolygon":
            raise ValueError(key)
        for f in data["features"]:
            row = g.qld_holder(f)
            if row and g.live_holders([row], day)[0]:
                geom = dict(type="Polygon", coordinates=f["geometry"]["rings"])
                yield g.title_identity(row.title), row.locator, "EPSG:4326", geom, f["attributes"]
        return
    if not data["features"]:
        return
    if data["numberMatched"] != len(data["features"]) or not data["crs"]["properties"]["name"].endswith(
        "EPSG::7844"
    ):
        raise ValueError(key + " unexpected WFS edition or CRS")
    for f in data["features"]:
        record = active_wfs(key, f, day)
        if record and f["geometry"] and f["geometry"]["type"] in ("Polygon", "MultiPolygon"):
            title, attrs = record
            yield title, f["id"], "EPSG:7844", f["geometry"], attrs


def read_native():
    freeze = sealed_records()
    results = defaultdict(list)
    for event in freeze["requests"]:
        key = event["key"]
        raw, day, record = edition(event, freeze)
        region = key.split("_")[0]
        titles = {
            t
            for row in read(base / "verified-groups.json").values()
            if row["region"] == region
            for t in row["titles"]
        }
        for title, identifier, crs, geometry, attrs in features(key, raw, day, titles):
            if title not in titles:
                continue
            geosha = store.put(canonical_json(geometry).encode())
            results[region].append(
                dict(
                    licence=title,
                    locator=identifier,
                    crs=crs,
                    geometry_sha256=geosha,
                    attributes=attrs,
                    edition=record,
                )
            )
    save("native.json", results)
    return results


if __name__ == "__main__":
    print({k: [r["licence"] for r in v] for k, v in read_native().items()})
