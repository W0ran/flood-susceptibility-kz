"""Read-only application services, explicit scope and conservative comparability."""

import math

from src.storage.queries import boundary_results, locate, shap_statistics

from .errors import APIError
from .schemas import (
    AggregateShapFactor,
    AggregateShapStatistics,
    Boundary,
    ClassShares,
    ClassStatistics,
    ComparisonItem,
    Selection,
    Summary,
    Version,
)

RUN_SQL = """SELECT r.*,m.feature_schema,g.definition AS grid_definition,
    ARRAY[ST_XMin(g.footprint),ST_YMin(g.footprint),
          ST_XMax(g.footprint),ST_YMax(g.footprint)] AS bbox,
    (SELECT jsonb_agg(to_jsonb(b) ORDER BY boundary_id) FROM (
        SELECT b.boundary_id,b.boundary_kind,b.admin_code,b.name,b.version
        FROM flood.boundaries b JOIN flood.boundary_coverage c USING(boundary_id)
        WHERE c.run_pk=r.run_pk ORDER BY b.boundary_id LIMIT 201) b) AS available_boundaries
    FROM flood.runs r JOIN flood.models m USING(data_kind,model_id,split_id,output_space)
    JOIN flood.grids g USING(data_kind,city_id,grid_id,grid_sha256)
    WHERE r.data_kind=%s AND (%s::text IS NULL OR r.city_id=%s)
      AND (%s::text IS NULL OR r.run_id=%s)
    ORDER BY r.created_at DESC,r.run_pk DESC"""


def require_kind(settings, kind):
    if kind == "synthetic_test" and not settings.allow_synthetic:
        raise APIError(403, "synthetic_disabled", "Synthetic results are disabled")


def version(run):
    boundaries = run.get("available_boundaries") or []
    return Version(
        **{k: run[k] for k in Version.model_fields if k in run},
        city=run["city_id"],
        boundaries=boundaries[:200],
        boundaries_truncated=len(boundaries) > 200,
    )


def selected_run(conn, city, kind, run_id=None):
    run = conn.execute(RUN_SQL + " LIMIT 1", (kind, city, city, run_id, run_id)).fetchone()
    if not run:
        raise APIError(404, "no_results", "No result matches the selected city and version")
    return run


def cities(conn, kind):
    rows = conn.execute("SELECT city_id,names,region FROM flood.cities ORDER BY city_id").fetchall()
    answer = []
    for row in rows:
        runs = conn.execute(
            RUN_SQL + " LIMIT 21", (kind, row["city_id"], row["city_id"], None, None)
        ).fetchall()
        answer.append(
            {
                "id": row["city_id"],
                "name": row["names"],
                "region": row["region"],
                "status": "available" if runs else "no_results",
                "results": [version(r) for r in runs[:20]],
                "results_truncated": len(runs) > 20,
                "shap_run_ids": [r["run_id"] for r in runs[:20] if r["shap_manifest_sha256"]],
            }
        )
    return answer


def summary(conn, query, run=None):
    run = run or selected_run(conn, query.city, query.data_kind, query.run_id)
    boundary = None
    domain, valid = run["domain_cells"], run["valid_cells"]
    if query.boundary_id:
        boundary = conn.execute(
            """SELECT boundary_id,boundary_kind,admin_code,name,version
            FROM flood.boundaries WHERE boundary_id=%s AND city_id=%s AND data_kind=%s""",
            (query.boundary_id, query.city, query.data_kind),
        ).fetchone()
        rows = boundary_results(conn, run["run_pk"], query.boundary_id, data_kind=query.data_kind)
        if not boundary or not rows:
            raise APIError(404, "boundary_unavailable", "Boundary statistics are unavailable")
        domain, valid = rows[0]["domain_cells"], rows[0]["valid_cells"]
        for row in rows:
            row["lower_inclusive"] = row["class_id"] == 1
            row["upper_inclusive"] = True
    else:
        rows = conn.execute(
            "SELECT * FROM flood.class_statistics WHERE run_pk=%s ORDER BY class_id",
            (run["run_pk"],),
        ).fetchall()
        if valid == 0:
            for row in rows:
                row["share_valid_area"] = None
    classes = [ClassStatistics(**{k: row[k] for k in ClassStatistics.model_fields}) for row in rows]
    return Summary(
        version=version(run),
        scope="administrative" if boundary else "analysis_domain",
        boundary=Boundary(**boundary) if boundary else None,
        domain_cells=domain,
        valid_cells=valid,
        valid_area_m2=valid * run["pixel_area_m2"],
        classes=classes,
        high_very_high_share=sum(c.share_valid_area for c in classes[3:]) if valid else None,
    )


def assets(conn, run):
    return {
        (a["bundle"], a["filename"]): a
        for a in conn.execute(
            "SELECT * FROM flood.assets WHERE run_pk=%s", (run["run_pk"],)
        ).fetchall()
    }


def explanation_inputs(run):
    try:
        metadata = run["metadata"]
        shap = metadata["shap"]
        features = run["feature_schema"]
        order = [f["name"] for f in features]
        sources = shap["source_files"]
        if (
            not order
            or len(set(order)) != len(order)
            or any(
                metadata[key]["feature_schema"] != features for key in ("training", "maps", "shap")
            )
            or [item["feature_id"] for item in sources] != order
            or shap["factor_files"] != [f"shap_{i:03d}.tif" for i in range(len(order))]
            or metadata["training"]["model_sha256"] != run["model_id"]
            or metadata["training"]["split_id"] != run["split_id"]
            or metadata["maps"]["experiment"] != shap["experiment"]
            or metadata["training"]["experiment"] != shap["experiment"]
            or shap["positive_class"] != 1
            or shap["output_space"] != "class_1_rf_score"
            or shap["experiment"]["data_kind"] != run["data_kind"]
            or any(
                shap[key] != run[key] or metadata["maps"][key] != run[key]
                for key in (
                    "city_id",
                    "grid_id",
                    "grid_sha256",
                    "model_id",
                    "split_id",
                    "output_space",
                )
            )
            or metadata["maps"]["run_id"] != run["run_id"]
            or metadata["maps"]["source_context"]
            != {key: shap[key] for key in ("city_id", "run_id", "grid_id")}
            or metadata["maps"]["input_provenance"]["manifest_sha256"]
            != run["shap_manifest_sha256"]
            or metadata["maps"]["classification_id"] != run["classification_id"]
            or any(
                not math.isfinite(shap["config"][key]) or shap["config"][key] < 0
                for key in ("export_atol", "rtol")
            )
        ):
            raise ValueError
        return order, sources
    except (KeyError, TypeError, ValueError):
        raise APIError(503, "inconsistent_artifact", "Invalid SHAP provenance") from None


def explain(conn, store, query):
    if query.city is None:
        rows = conn.execute(
            """WITH latest AS (SELECT DISTINCT ON(city_id) * FROM flood.runs
                WHERE data_kind=%s AND (%s::text IS NULL OR run_id=%s)
                ORDER BY city_id,created_at DESC,run_pk DESC)
            SELECT r.city_id FROM latest r JOIN flood.grids g
            USING(data_kind,city_id,grid_id,grid_sha256)
            WHERE ST_Covers(g.footprint,ST_SetSRID(ST_MakePoint(%s,%s),4326))""",
            (query.data_kind, query.run_id, query.run_id, query.lon, query.lat),
        ).fetchall()
        if len(rows) != 1:
            raise APIError(
                409 if rows else 404,
                "ambiguous_result" if rows else "no_results",
                "Select a city and result version" if rows else "No result covers this point",
            )
        city = rows[0]["city_id"]
    else:
        city = query.city
    run = selected_run(conn, city, query.data_kind, query.run_id)
    if not run["shap_manifest_sha256"]:
        raise APIError(409, "explanation_unavailable", "Selected result has no pixel SHAP bundle")
    order, sources = explanation_inputs(run)
    registered = assets(conn, run)
    grid = run["grid_definition"]
    raster_context = {}  # Directory-chain validation shared only inside this HTTP request.

    def pixel(bundle, filename):
        asset = registered.get((bundle, filename))
        if not asset:
            raise APIError(503, "asset_unavailable", "Required raster asset is unavailable")
        value, r, c = store.pixel(asset, grid, query.lon, query.lat, context=raster_context)
        if raster_context.setdefault("cell", (r, c)) != (r, c):
            raise APIError(503, "inconsistent_artifact", "Raster cells do not match")
        return value, r, c

    valid, row, column = pixel("maps", "valid.tif")
    if valid != 1 or pixel("shap", "valid.tif")[0] != 1:
        raise APIError(404, "nodata", "No valid result at this point")
    score = pixel("maps", "rf_score.tif")[0]
    shap_score = pixel("shap", "rf_score.tif")[0]
    class_value = pixel("maps", "classes.tif")[0]
    base = pixel("shap", "base.tif")[0]
    factors = [
        {
            "name": f["name"],
            "shap": pixel("shap", f"shap_{i:03d}.tif")[0],
            "value": store.feature_value(sources[i], grid, query, (row, column), raster_context),
            "value_unit": f["unit"],
        }
        for i, f in enumerate(run["feature_schema"])
    ]
    absolute_sum = math.fsum(abs(f["shap"]) for f in factors)
    for factor in factors:
        factor["importance"] = abs(factor["shap"])
        factor["share_percent"] = 100 * abs(factor["shap"]) / absolute_sum if absolute_sum else 0
    cfg = run["metadata"]["shap"]["config"]
    tolerance = cfg["export_atol"] + cfg["rtol"] * abs(score) + 1e-10
    error = abs(base + math.fsum(f["shap"] for f in factors) - score)
    legend = conn.execute(
        "SELECT * FROM flood.class_statistics WHERE run_pk=%s ORDER BY class_id", (run["run_pk"],)
    ).fetchall()
    matched = [
        c
        for c in legend
        if (score >= c["lower_bound"] if c["lower_inclusive"] else score > c["lower_bound"])
        and score <= c["upper_bound"]
    ]
    if (
        not 0 <= score <= 1
        or len(matched) != 1
        or matched[0]["class_id"] != class_value
        or error > tolerance
        or abs(shap_score - score) > tolerance
    ):
        raise APIError(503, "inconsistent_artifact", "Raster values fail consistency checks")
    location = {"status": "not_requested", "matches": []}
    if query.boundary_version:
        location = locate(
            conn,
            query.lon,
            query.lat,
            boundary_version=query.boundary_version,
            data_kind=query.data_kind,
        )
        location["matches"] = [b for b in location["matches"] if b["city_id"] == city]
        available = conn.execute(
            """SELECT EXISTS(SELECT 1 FROM flood.boundaries
            WHERE data_kind=%s AND city_id=%s AND version=%s) AS ok""",
            (query.data_kind, city, query.boundary_version),
        ).fetchone()["ok"]
        matches = location["matches"]
        location["status"] = (
            "missing_boundaries"
            if not available
            else "ambiguous"
            if any(
                sum(b["boundary_kind"] == kind for b in matches) > 1
                for kind in ("district", "city")
            )
            else "boundary"
            if any(b["on_boundary"] for b in matches)
            else "inside"
            if matches
            else "outside"
        )
    return {
        "version": version(run),
        "lat": query.lat,
        "lon": query.lon,
        "row": row,
        "column": column,
        "score": score,
        "class_id": int(class_value),
        "class_name": matched[0]["name"],
        "base_value": base,
        "factors": factors,
        "feature_order": order,
        "additivity_error": error,
        "additivity_tolerance": tolerance,
        "boundary_status": location["status"],
        "boundaries": [
            Boundary(**{k: b[k] for k in Boundary.model_fields}) for b in location["matches"]
        ],
    }


def comparison_signature(run):
    shap = run["metadata"].get("shap")
    maps = run["metadata"]["maps"]
    if not shap or not maps.get("experiment") or not shap.get("config"):
        raise APIError(409, "incomparable_results", "Comparison protocol is incomplete")
    if shap["config"]["feature_perturbation"] == "interventional" and (
        not shap.get("background_sha256") or not shap.get("background_ids")
    ):
        raise APIError(409, "incomparable_results", "SHAP background identity is incomplete")
    return (
        run["data_kind"],
        run["model_id"],
        run["split_id"],
        run["classification_id"],
        run["output_space"],
        run["feature_schema"],
        maps["experiment"],
        shap["config"]["feature_perturbation"],
        shap["config"]["model_output"],
        shap.get("background_sha256"),
        shap.get("background_ids"),
        shap["config"]["background_selection"],
        run["pixel_area_m2"],
        crs_units(run["grid_definition"]["crs"]),
    )


def crs_units(crs):
    from pyproj import CRS

    return tuple(axis.unit_name for axis in CRS.from_user_input(crs).axis_info)


def comparison_item(conn, selection, run, item):
    rows = shap_statistics(
        conn, run["run_pk"], data_kind=selection.data_kind, boundary_id=selection.boundary_id
    )
    statistics = None
    if rows:
        statistics = AggregateShapStatistics(
            **{k: rows[0][k] for k in AggregateShapStatistics.model_fields if k != "features"},
            features=[
                AggregateShapFactor(**{k: row[k] for k in AggregateShapFactor.model_fields})
                for row in rows
            ],
        )
    return ComparisonItem(
        **item.model_dump(),
        city=selection.city,
        class_share={
            key: item.classes[index].share_valid_area
            for index, key in enumerate(ClassShares.model_fields)
        },
        shap_status="available" if statistics is not None else "unavailable",
        shap_statistics=statistics,
    )


def compare(conn, query, settings):
    names = query.cities.split(",")
    runs = query.runs.split(",") if query.runs else [None] * len(names)
    boundaries = query.boundary_ids.split(",") if query.boundary_ids else [None] * len(names)
    if (
        not 2 <= len(names) <= 4
        or len(runs) != len(names)
        or len(boundaries) != len(names)
        or len(set(zip(names, runs, boundaries, strict=True))) != len(names)
    ):
        raise APIError(422, "invalid_comparison", "Supply 2 to 4 distinct aligned selections")
    try:
        selections = [
            Selection(
                city=c, run_id=r, boundary_id=int(b) if b else None, data_kind=query.data_kind
            )
            for c, r, b in zip(names, runs, boundaries, strict=True)
        ]
    except ValueError:
        raise APIError(422, "invalid_comparison", "Invalid comparison selection") from None
    selected = [selected_run(conn, s.city, s.data_kind, s.run_id) for s in selections]
    signatures = [comparison_signature(r) for r in selected]
    hashes = {r["bundle_sha256"] for r in selected}
    protocol = "same immutable result; common pixel eligibility domain"
    if len(hashes) > 1:
        accepted = [
            p
            for p in settings.comparison_protocols
            if p.data_kind == query.data_kind and hashes.issubset(p.bundle_sha256)
        ]
        if len(accepted) != 1:
            raise APIError(409, "incomparable_results", "An approved domain protocol is required")
        protocol = accepted[0].id
    items = [summary(conn, s, r) for s, r in zip(selections, selected, strict=True)]
    scopes = [
        (
            s.scope,
            s.boundary.boundary_kind if s.boundary else None,
            s.boundary.version if s.boundary else None,
        )
        for s in items
    ]
    if any(s != signatures[0] for s in signatures[1:]) or any(s != scopes[0] for s in scopes[1:]):
        raise APIError(
            409, "incomparable_results", "Model, classification or scope protocols differ"
        )
    if any(s.valid_cells == 0 for s in items):
        raise APIError(409, "incomparable_results", "A selected area has no valid coverage")
    return {
        "items": [
            comparison_item(conn, s, r, item)
            for s, r, item in zip(selections, selected, items, strict=True)
        ],
        "protocol": protocol,
    }
