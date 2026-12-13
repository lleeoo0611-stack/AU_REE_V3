"""Pair WA statewide archive and live-register check with the native complete title quotation."""

from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from hashlib import sha256
import json
from au_ree_v3 import geography as gis
from au_ree_v3.contracts import canonical_json
from au_ree_v3.sources import validate_capture_proof, source_json_bytes
from au_ree_v3.official_geography import government_point_cells, validate_government_point_cell
from au_ree_v3.census_display_standard import evidence_for, entry
import inputs as z
from geo_register import settings
from geo_fetch import base, read, save


def reviewed(p, x, report=save):
    refs = x["linked"]
    witnesses = {(q["sha256"], q["page"], q["scope_marker"], q["receipt_sha256"]) for q in refs.values()}
    if len(witnesses) != 1:
        return
    ((digest, page, marker, capture),) = witnesses
    proof = validate_capture_proof(z.store, capture, digest, settings.timezone)
    receipt = json.loads(z.store.read(capture))
    ed = dict(
        edition_id=sha256(source_json_bytes([receipt["requested_url"], digest])).hexdigest(),
        sha256=digest,
        receipt_sha256=capture,
        project_ids=receipt["project_ids"],
        kind=receipt["kind"],
        bytes=receipt["bytes"],
        url=receipt["requested_url"],
        final_url=receipt["final_url"],
        acquired_at=receipt["acquired_at"],
        event_acquired_at=receipt["acquired_at"],
        reacquired_at=None,
        temporal_evidence=[asdict(proof)],
        publication_date=None,
        integrity="EXACT_SHA",
    )
    lines = z.survey.pages(digest)[page - 1].splitlines()
    hits = []
    for width in range(min(20, len(lines))):
        for start in range(1, len(lines) - width + 1):
            quote = gis.complete_licence_list_quote(lines, start, start + width)
            if marker.casefold() in quote.casefold() and gis.quoted_title_ids(quote) == set(refs):
                hits.append([start, start + width])
        if hits:
            break
    if not hits:
        return
    layers = read(Path("config/research_profiles/wa_tenement_bindings_v1.json"))["layers"]
    known = defaultdict(list)
    known[digest].append(ed)
    archives = (
        read(base / "acquisition-inputs.json")["wa_editions"]
        if (base / "acquisition-inputs.json").exists()
        else read(z.R.parent / "au-ree-r102/sources.json")["editions"]
    )
    for item in archives:
        if item["sha256"] in layers:
            known[item["sha256"]].append(item)
    spec = dict(
        schema=gis.SCHEMA,
        cutoff=z.board["cutoff"],
        timezone=settings.timezone.key,
        layers=layers,
        unbound_projects={},
    )
    candidates = []
    for layer in layers:
        spec["bindings"] = [
            dict(
                project_id=p,
                issuer_sha256=digest,
                issuer_page=page,
                issuer_lines=hits,
                project_marker=marker,
                licences=sorted(refs),
                layer_sha256=layer,
                statewide_archive_capture_sha256=known[layer][0]["receipt_sha256"],
            )
        ]
        selected, summary = gis.review_tenement_representatives(
            spec,
            spec,
            known,
            z.store,
            SimpleNamespace(projects=list(z.registry.values())),
            set(),
            sha256(canonical_json(spec).encode()).hexdigest(),
        )
        report("wa-" + p + "-" + layer[:7] + ".json", {"spec": spec, "selected": selected, "summary": summary})
        if p in selected:
            candidates.append(selected[p])
    if not candidates:
        return
    point = max(candidates, key=lambda q: q["dataset_version_date"])
    cells = government_point_cells({"selected": {p: point}})
    ordered = []
    for key in ("latitude", "longitude"):
        item = cells[p, key] | dict(project_id=p, column_id=key)
        validate_government_point_cell(item)
        ordered.append(item)
    ev = evidence_for(ordered[0], {})
    ev["quote"] = point["tenements"][0]["project_link"]["quote"]
    coords = [i["value"] for i in ordered]
    value = entry(
        ", ".join(coords),
        "VERIFIED_GEOGRAPHY",
        ev,
        badges=["LOCATION_METHOD"],
        geometry_role=gis.TENEMENT_POINT_ROLE,
        coordinates=coords,
        scope=", ".join(sorted(refs)),
        unit="degrees",
        datum="WGS84",
        basis=gis.TENEMENT_POINT_METHOD,
    )
    return dict(
        project_id=p,
        column_id="coordinates",
        entry=value,
        note="G-15 礦權代表點，依西澳官方版次與發行人列出的完整權號計算。此為等面積聯集中心，僅供展示。",
    )
