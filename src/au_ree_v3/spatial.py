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
