import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import Field

from .errors import APIError
from .schemas import Boundary, CityId, DataKind, Identifier, Schema, Version
from .services import require_kind, selected_run, version

router = APIRouter(prefix="/api/v1", tags=["Boundaries"])


class BoundaryMapQuery(Schema):
    city: CityId
    run_id: Identifier | None = None
    data_kind: DataKind = "real"
    boundary_version: Identifier


class Geometry(Schema):
    type: Literal["MultiPolygon"]
    coordinates: list[Any]


class BoundaryProperties(Boundary):
    geometry_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class BoundaryFeature(Schema):
    type: Literal["Feature"] = "Feature"
    id: int
    geometry: Geometry
    properties: BoundaryProperties


class BoundaryMap(Schema):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    contract_version: Literal["tg28-v1"] = "tg28-v1"
    version: Version
    boundary_version: str
    truncated: bool
    features: list[BoundaryFeature] = Field(max_length=200)


def boundary_map(conn: Any, query: BoundaryMapQuery) -> BoundaryMap:
    run = selected_run(conn, query.city, query.data_kind, query.run_id)
    rows = conn.execute(
        """WITH candidates AS (
        SELECT b.boundary_id,b.boundary_kind,b.admin_code,b.name,b.version,
            b.geometry_sha256,b.geom
        FROM flood.boundaries b JOIN flood.boundary_coverage c USING(boundary_id)
        WHERE c.run_pk=%s AND b.city_id=%s AND b.data_kind=%s
          AND b.boundary_kind='district' AND b.version=%s
        ORDER BY b.boundary_id LIMIT 201)
        SELECT boundary_id,boundary_kind,admin_code,name,version,geometry_sha256,
            CASE WHEN SUM(ST_NPoints(geom)) OVER ()<=30000
                THEN ST_AsGeoJSON(geom,9) END AS geometry
        FROM candidates ORDER BY boundary_id""",
        (run["run_pk"], query.city, query.data_kind, query.boundary_version),
    ).fetchall()
    if not rows:
        raise APIError(404, "boundary_unavailable", "Registered district geometry is unavailable")
    selected = rows[:200]
    if (
        any(row["geometry"] is None for row in selected)
        or sum(len(row["geometry"].encode()) for row in selected if row["geometry"] is not None)
        > 1_000_000
    ):
        raise APIError(503, "boundary_geometry_limit", "District geometry exceeds display limits")
    return BoundaryMap(
        version=version(run),
        boundary_version=query.boundary_version,
        truncated=len(rows) > 200,
        features=[
            BoundaryFeature(
                id=row["boundary_id"],
                geometry=Geometry(**json.loads(row["geometry"])),
                properties=BoundaryProperties(
                    **{key: row[key] for key in BoundaryProperties.model_fields}
                ),
            )
            for row in selected
        ],
    )


@router.get("/boundaries", response_model=BoundaryMap)
def boundaries(request: Request, query: Annotated[BoundaryMapQuery, Query()]) -> BoundaryMap:
    require_kind(request.app.state.settings, query.data_kind)
    with request.app.state.database.connection() as conn:
        return boundary_map(conn, query)
