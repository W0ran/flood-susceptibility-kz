"""HTTP layer; blocking database/raster work runs in FastAPI's thread pool."""

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from . import services
from .errors import APIError
from .schemas import (
    CitiesQuery,
    City,
    CityId,
    CompareQuery,
    Comparison,
    Explain,
    ExplainQuery,
    ExportQuery,
    Selection,
    Summary,
)

router = APIRouter(prefix="/api/v1")
health = APIRouter()


@health.get("/health", tags=["Operations"])
def live():
    return {"status": "alive"}


@health.get("/ready", tags=["Operations"])
def ready(request: Request):
    request.app.state.database.ready()
    request.app.state.tile_service.ready()
    return {"status": "ready"}


@router.get("/cities", response_model=list[City], tags=["Cities"])
def cities(request: Request, query: Annotated[CitiesQuery, Query()]):
    services.require_kind(request.app.state.settings, query.data_kind)
    with request.app.state.database.connection() as conn:
        return services.cities(conn, query.data_kind)


@router.get("/summary", response_model=Summary, tags=["Summary"])
def summary(request: Request, query: Annotated[Selection, Query()]):
    services.require_kind(request.app.state.settings, query.data_kind)
    with request.app.state.database.connection() as conn:
        return services.summary(conn, query)


@router.get("/explain", response_model=Explain, tags=["Explain"])
def explain(request: Request, query: Annotated[ExplainQuery, Query()]):
    services.require_kind(request.app.state.settings, query.data_kind)
    with request.app.state.database.connection() as conn:
        return services.explain(conn, request.app.state.rasters, query)


@router.get("/compare", response_model=Comparison, tags=["Compare"])
def compare(request: Request, query: Annotated[CompareQuery, Query()]):
    services.require_kind(request.app.state.settings, query.data_kind)
    with request.app.state.database.connection() as conn:
        return services.compare(conn, query, request.app.state.settings)


@router.get(
    "/export/{city}",
    tags=["Export"],
    response_class=StreamingResponse,
    responses={
        200: {"content": {"image/tiff": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def export(request: Request, city: CityId, query: Annotated[ExportQuery, Query()]):
    services.require_kind(request.app.state.settings, query.data_kind)
    with request.app.state.database.connection() as conn:
        run = services.selected_run(conn, city, query.data_kind, query.run_id)
        if query.format == "pdf":
            raise APIError(
                501, "pdf_export_not_implemented", "PDF report generation belongs to TG-27"
            )
        asset = services.assets(conn, run).get(("maps", query.layer + ".tif"))
        if not asset:
            raise APIError(503, "asset_unavailable", "Export raster is unavailable")
        stream = request.app.state.rasters.export_stream(asset)

    def chunks():
        try:
            while block := stream.read(256 * 1024):
                yield block
        finally:
            stream.close()

    return StreamingResponse(
        chunks(),
        media_type="image/tiff",
        background=BackgroundTask(stream.close),
        headers={
            "Content-Disposition": f'attachment; filename="{city}-{query.layer}.tif"',
            "Content-Length": str(asset["size_bytes"]),
            "ETag": '"' + asset["sha256"] + '"',
            "X-Data-Kind": query.data_kind,
            "X-Run-ID": quote(run["run_id"], safe=""),
            "X-Model-ID": run["model_id"],
            "X-Classification-ID": run["classification_id"],
        },
    )
