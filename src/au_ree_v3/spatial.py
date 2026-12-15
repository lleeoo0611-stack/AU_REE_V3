"""GIS projection over the same anchored observations. No coordinate inference."""

SCHEMA = (
    "CREATE INDEX point_facts ON fact(project_id,anchor_id) WHERE quantity='coordinates'",
    """CREATE VIEW spatial_observation AS
        WITH paired AS (
          SELECT f.id AS fact_id,f.project_id,f.status,a.sha256,a.locator,
              coalesce(f.metadata->>'$.latitude',f.metadata->>'$.coordinates[0]') AS lat,
              coalesce(f.metadata->>'$.longitude',f.metadata->>'$.coordinates[1]') AS lon,
              coalesce(f.metadata->>'$.crs',a.metadata->>'$.crs',f.metadata->>'$.datum') AS crs,
              f.metadata->>'$.geometry_role' AS role
          FROM attributed_fact f JOIN evidence_anchor a ON a.id=f.anchor_id
          WHERE f.quantity='coordinates'
        )
        SELECT fact_id,project_id,cast(lat AS TEXT) AS latitude,cast(lon AS TEXT) AS longitude,
            crs,role,sha256,locator,status
        FROM paired WHERE
          CASE WHEN json_valid(lat) AND json_valid(lon)
               THEN json_type(lat) IN ('integer','real') AND json_type(lon) IN ('integer','real')
                AND cast(lat AS REAL) BETWEEN -90 AND 90 AND cast(lon AS REAL) BETWEEN -180 AND 180
               ELSE 0 END""",
)


def rebuild_spatial(db):
    """The view updates with every committed fact. Audit excluded pairs and missing evidence."""
    points = db.execute("""SELECT role,count(*),sum(crs IS NULL),sum(sha256 IS NULL)
                           FROM spatial_observation GROUP BY role ORDER BY role""").fetchall()
    total, = db.execute("SELECT count(*) FROM fact WHERE quantity='coordinates'").fetchone()
    valid = sum(row[1] for row in points)
    return dict(observations=total, points=valid, excluded=total-valid,
                roles={role or "UNSPECIFIED": count for role, count, _, _ in points},
                missing_crs=sum(row[2] for row in points), missing_source=sum(row[3] for row in points))


def _site_checks(row):
    """Validate entered axes against evidence, without promoting a display coordinate."""
    import json
    from decimal import Decimal, InvalidOperation
    from .geography import infrastructure_site_compatibility, official_point_role, SITE_ROLES

    _, project, lat, lon, crs, role, sha, locator, status, data, integrity = row
    proof = json.loads(data)
    reasons = []
    if integrity != "EXACT_SHA":
        reasons.append("original unavailable")
    if not locator or crs not in ("WGS84", "EPSG:4326"):
        reasons.append("unbound locator or coordinate reference")
    if not (-45 <= float(lat) <= -10 and 110 <= float(lon) <= 156):
        reasons.append("outside study geography")
    if proof.get("project_id", project) != project:
        reasons.append("different project")
    registered = role
    # A generic site can have a more specific native role. Preserve the incoming
    # role and require the exact project-specific original for any refinement.
    if (registered == "GOVERNMENT_SITE_POINT" and integrity == "EXACT_SHA"
            and proof.get("project_id") == project and proof.get("source_sha256") == sha
            and proof.get("project_link") and proof.get("geometry_role") in SITE_ROLES
            and official_point_role(proof.get("native_role")) == proof["geometry_role"]):
        role = proof["geometry_role"]
    if proof.get("source_sha256", sha) != sha or (registered != "GOVERNMENT_SITE_POINT"
                                                 and proof.get("geometry_role", role) != role):
        reasons.append("different source or geometry")
    if proof.get("coordinates") is not None:
        try:
            native = tuple(Decimal(str(v)) for v in proof["coordinates"])
        except (InvalidOperation, TypeError):
            native = ()
        if native != (Decimal(lon), Decimal(lat)):
            reasons.append("coordinate axis or value mismatch")
    if role in SITE_ROLES and proof.get("native_role"):
        stated = official_point_role(proof["native_role"])
        if stated in SITE_ROLES and stated != role:
            reasons.append("different point purpose")
    clock = proof.get("temporal_decision") or {}
    precision = proof.get("precision")
    outcome = infrastructure_site_compatibility({
        "location_role": role, "source_sha256": sha, "crs": crs,
        "locator": {"native_id": proof.get("native_id")},
        "feature_effective_date": proof.get("feature_effective_date", proof.get("dataset_version_date")),
        "temporal_decision": clock, "project_link": proof.get("project_link"),
        "geometry": {"type": "Point", "coordinates": [float(lon), float(lat)]},
        "precision": precision if isinstance(precision, dict) else {}})
    reasons.extend(outcome["incompatible_dimensions"])
    reasons.extend(outcome["missing_dimensions"])
    if proof.get("display_only") or status not in {"verified", "formal"}:
        reasons.append("no research use approval")
    return dict(project=project, sha256=sha, locator=locator, role=role, registered=registered, crs=crs, precision=precision,
                site_candidate=not reasons, missing=reasons)


def review_sites(db):
    """Record per-observation eligibility. Display digits are not positional accuracy."""
    from collections import Counter
    import json

    reasons = Counter()
    roles = Counter()
    count = sites = confirmed = 0
    for row in db.execute("""SELECT s.fact_id,s.project_id,s.latitude,s.longitude,s.crs,s.role,s.sha256,s.locator,s.status,a.metadata,d.integrity FROM spatial_observation s
            JOIN fact f ON f.id=s.fact_id JOIN evidence_anchor a ON a.id=f.anchor_id
            LEFT JOIN document_version d ON d.sha256=s.sha256 ORDER BY s.fact_id"""):
        checks = _site_checks(row)
        reasons.update(checks["missing"])
        roles[checks["role"] or "unresolved"] += 1
        count += 1
        sites += int(checks["site_candidate"])
        confirmed += int(row[-1] == "EXACT_SHA")
        db.execute("""INSERT INTO fact_validation(fact_id,purpose,rule,version,status,reason,metadata)
                VALUES(?,'infrastructure origin','site compatibility','1',?,?,?)
                ON CONFLICT(fact_id,purpose,rule,version) DO UPDATE SET
                status=excluded.status,reason=excluded.reason,metadata=excluded.metadata
                WHERE metadata IS NOT excluded.metadata""",
                   (row[0], "candidate" if checks["site_candidate"] else "blocked",
                    ", ".join(checks["missing"]) or "requires official network layer",
                    json.dumps(checks, ensure_ascii=False, sort_keys=True, separators=(",", ":"))))
    return dict(points=count, exact_original=confirmed, site_candidates=sites, roles=dict(sorted(roles.items())),
                blockers=dict(sorted(reasons.items())))


def replay_point_layers(db, cas):
    """Optional offline audit of the actual point features. No synthetic receipt replacement."""
    import json
    from pathlib import Path
    from .official_geography import verify_native_position, replay_feature_witness
    from .sources import ContentStore

    store = ContentStore(Path(cas))
    results = {}
    current = payload = None
    for fid, sha, role, lat, lon, metadata, locator, quote in db.execute("""
            SELECT s.fact_id,s.sha256,coalesce(v.metadata->>'$.role',s.role),s.latitude,s.longitude,a.metadata,s.locator,a.quote
            FROM spatial_observation s JOIN fact f ON s.fact_id=f.id
            JOIN evidence_anchor a ON a.id=f.anchor_id
            LEFT JOIN fact_validation v ON v.fact_id=f.id AND v.purpose='infrastructure origin'
                AND v.rule='site compatibility' AND v.version='1'
            ORDER BY s.sha256,f.id"""):
        if sha != current:
            current = sha
            payload = store.read(sha) if sha and store.path(sha).is_file() else None
        result = "original unavailable"
        if payload and role == "GOVERNMENT_SITE_POINT" and (locator or "").startswith("feature="):
            result = replay_feature_witness(payload, locator, quote, lon, lat)
        elif payload:
            result = verify_native_position(json.loads(metadata), payload, lon, lat, role)
        results[fid] = {"sha256": sha, "result": result}
    return results
