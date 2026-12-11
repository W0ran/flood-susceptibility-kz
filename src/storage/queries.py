"""Read-only TG-25 handoff. Administrative matches never come from analysis AOIs."""

import math

POINT_SQL = """
WITH p AS (SELECT ST_SetSRID(ST_MakePoint(%s,%s),4326) AS geom)
SELECT b.boundary_id,b.city_id,b.boundary_kind,b.admin_code,b.name,b.version,
       ST_Contains(b.geom,p.geom) AS strictly_inside,
       NOT ST_Contains(b.geom,p.geom) AS on_boundary
FROM flood.boundaries b CROSS JOIN p
WHERE b.data_kind=%s AND b.version=%s AND b.geom && p.geom AND ST_Covers(b.geom,p.geom)
ORDER BY b.city_id,b.boundary_kind,b.admin_code,b.boundary_id
"""


def validate_coordinates(longitude, latitude):
    if (
        isinstance(longitude, bool)
        or isinstance(latitude, bool)
        or not isinstance(longitude, (int, float))
        or not isinstance(latitude, (int, float))
        or not math.isfinite(longitude)
        or not math.isfinite(latitude)
        or not -180 <= longitude <= 180
        or not -90 <= latitude <= 90
    ):
        raise ValueError("Coordinates must be finite WGS84 longitude/latitude")


def require_kind(data_kind):
    if data_kind not in {"real", "synthetic_test"}:
        raise ValueError("Explicit data_kind must be real or synthetic_test")


def locate(connection, longitude, latitude, *, boundary_version, data_kind="real"):
    validate_coordinates(longitude, latitude)
    require_kind(data_kind)
    if not isinstance(boundary_version, str) or not boundary_version.strip():
        raise ValueError("Supply an explicit boundary_version")
    matches = connection.execute(
        POINT_SQL, (longitude, latitude, data_kind, boundary_version)
    ).fetchall()
    districts = [m for m in matches if m["boundary_kind"] == "district"]
    cities = [m for m in matches if m["boundary_kind"] == "city"]
    available = connection.execute(
        "SELECT EXISTS(SELECT 1 FROM flood.boundaries WHERE data_kind=%s AND version=%s) AS ok",
        (data_kind, boundary_version),
    ).fetchone()["ok"]
    status = (
        "missing_boundaries"
        if not available
        else "ambiguous"
        if len(districts) > 1 or len({m["city_id"] for m in matches}) > 1 or len(cities) > 1
        else "boundary"
        if any(m["on_boundary"] for m in matches)
        else "inside"
        if matches
        else "outside"
    )
    return {"status": status, "matches": matches}


def results(connection, city_id, *, data_kind="real", run_id=None):
    require_kind(data_kind)
    return connection.execute(
        """SELECT r.*, s.semantics,
            (SELECT jsonb_agg(to_jsonb(c) ORDER BY class_id)
             FROM flood.class_statistics c WHERE c.run_pk=r.run_pk) AS classes,
            (SELECT jsonb_agg(to_jsonb(a) ORDER BY bundle,filename)
             FROM flood.assets a WHERE a.run_pk=r.run_pk) AS assets
        FROM flood.runs r JOIN flood.models m USING (data_kind,model_id,split_id,output_space)
        JOIN flood.score_spaces s USING (method,output_space)
        WHERE r.city_id=%s AND r.data_kind=%s AND (%s::text IS NULL OR r.run_id=%s)
        ORDER BY r.created_at DESC,r.run_pk DESC""",
        (city_id, data_kind, run_id, run_id),
    ).fetchall()


def shap_statistics(connection, run_pk, *, data_kind="real", boundary_id=None):
    require_kind(data_kind)
    return connection.execute(
        """SELECT s.*, c.feature_id,c.signed_mean,c.mean_absolute,c.unit
        FROM flood.shap_summaries s JOIN flood.shap_contributions c USING (summary_id)
        WHERE s.run_pk=%s AND s.data_kind=%s
          AND s.boundary_id IS NOT DISTINCT FROM %s::bigint
        ORDER BY c.mean_absolute DESC NULLS LAST,c.feature_id""",
        (run_pk, data_kind, boundary_id),
    ).fetchall()


def boundary_results(connection, run_pk, boundary_id, *, data_kind="real"):
    require_kind(data_kind)
    return connection.execute(
        """SELECT b.*,c.class_id,c.pixel_count,c.pixel_count*r.pixel_area_m2 AS area_m2,
        CASE WHEN b.valid_cells=0 THEN NULL ELSE c.pixel_count::float8/b.valid_cells
        END AS share_valid_area,s.name,s.lower_bound,s.upper_bound,s.colour
        FROM flood.boundary_coverage b JOIN flood.runs r USING (run_pk)
        JOIN flood.boundary_classes c USING (run_pk,boundary_id)
        JOIN flood.class_statistics s ON s.run_pk=c.run_pk AND s.class_id=c.class_id
        WHERE b.run_pk=%s AND b.boundary_id=%s AND b.data_kind=%s ORDER BY c.class_id""",
        (run_pk, boundary_id, data_kind),
    ).fetchall()
