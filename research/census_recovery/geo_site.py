"""Prefer a unique named state deposit inside an independently bound title."""

from collections import defaultdict
from decimal import Decimal
from urllib.parse import urlsplit
import json, subprocess
from au_ree_v3.geography import contained_by_title, SITE_ROLES
from au_ree_v3.official_geography import wgs84_point, unique_government_point
from au_ree_v3.native_geography import read_geography_edition, read_state_wfs_location
from au_ree_v3.government_title_editions import edition_date, recorded_headers
from au_ree_v3.sources import capture_edition, HttpResult, validate_capture_proof
from au_ree_v3.census_display_standard import entry
from au_ree_v3.contracts import canonical_json
from geo_register import settings
from geo_fetch import store
import inputs as z


def deposit(p, record, details, features):
    key = "VIC_MINSITE"
    if key not in details["state_acquisition"] or not details["native_sites"]:
        return
    rec = details["state_acquisition"][key]
    url = rec["requested_url"]
    seed = dict(
        url=url,
        source_key=key,
        project_ids=[p],
        publisher=urlsplit(url).hostname,
        source_keys=[key],
        historical_sha256=[],
        references=[],
    )
    response = HttpResult(
        **{k: rec.get(k) for k in ("status", "final_url", "at", "http_status", "response_mime", "headers")},
        payload=store.read(rec["sha256"]),
    )
    _, edition = capture_edition(seed, response, store, settings, defaultdict(list), defaultdict(list))
    manifest = dict(timezone=settings.timezone.key, cutoff=settings.research_cutoff.isoformat())
    payload, decision = read_geography_edition(store, edition, key, manifest)
    proof = validate_capture_proof(store, edition["receipt_sha256"], rec["sha256"], settings.timezone)
    day, basis, temporal = edition_date(
        dict(source_sha256=rec["sha256"], acquired_at=rec["at"]), payload, "VIC", proof, settings
    )
    candidates = []
    for site in details["native_sites"]:
        identity = site["native_locator"]["native_id"]
        native = read_state_wfs_location(payload, key, identity)
        if native["location_role"] not in SITE_ROLES:
            continue
        a, b = native["axes"]
        converted = subprocess.run(
            ["gdaltransform", "-s_srs", a["crs"], "-t_srs", b["crs"]],
            input=" ".join(a["coordinates"]) + "\n",
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
        )
        if any(
            Decimal(v).quantize(Decimal(token)) != Decimal(token)
            for v, token in zip(converted.stdout.split(), b["coordinates"])
        ):
            continue
        tokens, xy = wgs84_point(
            dict(zip(("longitude", "latitude"), b["coordinates"])), native["geometry"], native["crs"]
        )
        within = contained_by_title(xy, features)
        if not any(
            record["linked"][t]["scope_marker"].casefold() == native["native_name"].casefold() for t in within
        ):
            continue
        candidates.append(dict(eligible=True, site=native, matching_titles=within, xy=xy, tokens=tokens))
    selected, _ = unique_government_point(candidates)
    if not selected:
        return
    native = selected["site"]
    lon, lat = selected["xy"]
    loc = native["native_locator"]
    headers, mode = recorded_headers(rec, payload)
    metadata = dict(
        geometry_role=native["location_role"],
        display_only=True,
        mcda_eligible=False,
        body=selected,
        issuer_scope=record["linked"],
        official_boundaries=[{k: v for k, v in f.items() if k != "geometry"} for f in features],
        precision=native["positional_accuracy"],
        acquired_at=rec["at"],
        response_headers=headers,
        header_recording_mode=mode,
        http_status=rec["http_status"],
        receipt_sha256=edition["receipt_sha256"],
        source_decision=decision,
        temporal_decision=temporal.to_dict(),
        temporal_decision_id=temporal.decision_id,
        edition_basis=basis,
        dataset_version_date=day.isoformat(),
        rule_id="VIC_MINSITE / G-15 / CAPTURE_AS_EDITION",
        transformation="EPSG:4283 -> EPSG:7844 at native precision; EPSG:7844 -> EPSG:4326",
    )
    ev = dict(
        sha256=rec["sha256"],
        url=url,
        page=None,
        published_at="",
        locator=loc["feature_id"] + " " + loc["field"] + "=" + loc["native_id"],
        quote=canonical_json({k: v["text"] for k, v in native["native_fields"].items()}),
        metadata=metadata,
    )
    item = entry(
        lat + ", " + lon,
        "VERIFIED_GEOGRAPHY",
        ev,
        badges=["LOCATION_METHOD"],
        geometry_role="GOVERNMENT_SITE_POINT",
        coordinates=[lat, lon],
        unit="degrees",
        datum="WGS84",
        scope=", ".join(selected["matching_titles"]),
        raw_value=", ".join(selected["tokens"][::-1]),
        basis=native["raw_role"],
    )
    return dict(
        project_id=p,
        column_id="coordinates",
        entry=item,
        note="維州 MINSITE 官方資源中心，權號與專案原件相符。原始精度欄未標單位，不作基礎設施距離推算。",
    )
