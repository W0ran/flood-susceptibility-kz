from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Path, Query, Request, Response

from ..schemas import CityId
from ..services import require_kind
from .schemas import Layers, Legend, ResultQuery, TileJSON, TileQuery

router = APIRouter(tags=["Tiles"])
Coordinate = Annotated[int, Path(ge=0, le=2**24 - 1)]
Zoom = Annotated[int, Path(ge=0, le=24)]


@router.get("/api/v1/tiles/{city}/layers", response_model=Layers)
def layers(request: Request, city: CityId, query: Annotated[ResultQuery, Query()]) -> Layers:
    require_kind(request.app.state.settings, query.data_kind)
    with request.app.state.database.connection() as conn:
        return request.app.state.tile_service.layers(conn, city, query)


@router.get("/api/v1/tiles/{city}/legend", response_model=Legend)
def legend(request: Request, city: CityId, query: Annotated[ResultQuery, Query()]) -> Legend:
    require_kind(request.app.state.settings, query.data_kind)
    with request.app.state.database.connection() as conn:
        return request.app.state.tile_service.legend(conn, city, query)


@router.get("/api/v1/tiles/{city}/tilejson.json", response_model=TileJSON)
def tilejson(request: Request, city: CityId, query: Annotated[TileQuery, Query()]) -> TileJSON:
    require_kind(request.app.state.settings, query.data_kind)
    service = request.app.state.tile_service
    with request.app.state.database.connection() as conn:
        context = service.context(conn, city, query)
    return service.tilejson(context, query)


@router.get(
    "/tiles/{city}/{z}/{x}/{y}.png",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}},
        304: {"description": "Unchanged verified tile"},
    },
)
def tile(
    request: Request,
    city: CityId,
    z: Zoom,
    x: Coordinate,
    y: Coordinate,
    query: Annotated[TileQuery, Query()],
) -> Response:
    require_kind(request.app.state.settings, query.data_kind)
    service = request.app.state.tile_service
    service.validate_xyz(x, y, z)
    with request.app.state.database.connection() as conn:
        context = service.context(conn, city, query)
    result, cache_status = service.tile(context, query, x, y, z)
    control = (
        "public, max-age=3600, immutable"
        if query.run_id and query.data_kind == "real"
        else ("private, max-age=0, must-revalidate")
    )
    headers = {
        "ETag": result.etag,
        "Cache-Control": control,
        "Vary": "Origin",
        "X-Tile-Cache": cache_status,
        "X-Data-Kind": query.data_kind,
        "X-Run-ID": quote(context.run["run_id"], safe=""),
        "X-Model-ID": context.run["model_id"],
        "X-Grid-SHA256": context.run["grid_sha256"],
        "X-Classification-ID": context.run["classification_id"],
    }
    supplied = request.headers.get("if-none-match", "")
    matches = {value.strip().removeprefix("W/") for value in supplied[:2048].split(",")}
    if result.etag in matches or "*" in matches:
        return Response(status_code=304, headers=headers)
    return Response(result.png, media_type="image/png", headers=headers)
