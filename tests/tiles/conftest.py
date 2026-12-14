import hashlib
import importlib.util
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import httpx
import numpy as np
import pytest
import rasterio
from affine import Affine
from psycopg import Connection, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb
from pyproj import Transformer
from rasterio.shutil import copy as copy_cog
from src.api.config import Settings
from src.api.main import create_app
from src.api.services import RUN_SQL
from src.api.tiles.service import TileService
from src.model.random_forest import grid_sha256
from src.storage.artifacts import footprint
from src.storage.database import connect, migrate
from src.storage.ingest import ingest

spec = importlib.util.spec_from_file_location(
    "tg26_api_fixtures", Path(__file__).parents[1] / "api" / "conftest.py"
)
legacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(legacy)
bundles = legacy.bundles


@contextmanager
def serve_tile_process(settings: Settings) -> Iterator[str]:
    environment = os.environ.copy()
    environment.pop("PGPASSWORD", None)
    for name, value in settings.model_dump(mode="json").items():
        if name == "database_url":
            value = settings.database_url.get_secret_value()
        environment["FLOOD_API_" + name.upper()] = (
            json.dumps(value) if isinstance(value, (list, dict)) else str(value)
        )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    environment["TG26_SERVER_PORT"] = str(port)
    repository = Path(__file__).parents[2]
    environment["PYTHONPATH"] = str(repository)
    with TemporaryDirectory(prefix="tg26-http-") as temporary:
        stop = Path(temporary) / "stop"
        environment["TG26_SERVER_STOP_FILE"] = str(stop)
        process = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("server.py"))],
            cwd=repository,
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            url = f"http://127.0.0.1:{port}"
            deadline = time.monotonic() + 40
            with httpx.Client(base_url=url, timeout=2) as client:
                while True:
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("Tile benchmark server did not start")
                    try:
                        if client.get("/ready").status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.05)
            yield url
        finally:
            stop.touch()
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                raise RuntimeError("Tile benchmark server did not stop gracefully") from None


def make_cogs(
    root: Path, shape: tuple[int, int], crs: str, affine: Affine, boundaries: list[float], seed: int
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    root.mkdir()
    generator = np.random.default_rng(seed)
    score = generator.random(shape, dtype=np.float32)
    valid = np.ones(shape, dtype="uint8")
    height, width = shape
    valid[height // 3 : height // 2, width // 3 : width // 2] = 0
    valid[: height // 12] = 0
    classes = (np.searchsorted(boundaries[1:-1], score, side="left") + 1).astype("uint8")
    score[valid == 0] = -9999
    classes[valid == 0] = 0
    records = []
    for name, data, nodata, unit, method in (
        ("classes", classes, 0, "susceptibility_class", "NEAREST"),
        ("rf_score", score, -9999, "class_1_rf_score", "AVERAGE"),
        ("valid", valid, 255, "eligibility", "NEAREST"),
    ):
        raw, cog = root / (name + "-source.tif"), root / (name + ".tif")
        with rasterio.open(
            raw,
            "w",
            driver="GTiff",
            count=1,
            width=width,
            height=height,
            dtype=data.dtype,
            crs=crs,
            transform=affine,
            nodata=nodata,
            tiled=True,
            blockxsize=256,
            blockysize=256,
        ) as target:
            target.write(data, 1)
            target.update_tags(units=unit, artifact_notice="SYNTHETIC SOFTWARE TEST")
        copy_cog(
            raw,
            cog,
            driver="COG",
            BLOCKSIZE=256,
            COMPRESS="DEFLATE",
            RESAMPLING=method,
            OVERVIEW_COUNT=3,
            NUM_THREADS="1",
        )
        raw.unlink()
        with rasterio.open(cog) as source:
            records.append(
                {
                    "filename": name + ".tif",
                    "uri": cog.as_uri(),
                    "sha256": hashlib.sha256(cog.read_bytes()).hexdigest(),
                    "size_bytes": cog.stat().st_size,
                    "unit": unit,
                    "role": {
                        "classes": "susceptibility_classes",
                        "rf_score": "rf_sampling_score",
                        "valid": "validity_mask",
                    }[name],
                    "raster_metadata": {
                        "crs": crs,
                        "transform": list(affine)[:6],
                        "shape": list(shape),
                        "nodata": source.nodata,
                        "dtype": source.dtypes[0],
                        "image_structure": source.tags(ns="IMAGE_STRUCTURE"),
                    },
                }
            )
    grid = {"crs": crs, "transform": list(affine)[:6], "shape": list(shape)}
    counts = [int(np.sum(classes == value)) for value in range(1, 6)]
    return {
        "grid": grid,
        "counts": counts,
        "valid": int(np.sum(valid)),
        "domain": height * width,
    }, records


def register_scene(
    conn: Connection,
    source_pk: int,
    root: Path,
    name: str,
    shape: tuple[int, int],
    epsg: int,
    rotation: float,
    seed: int,
) -> int:
    original = conn.execute("SELECT * FROM flood.runs WHERE run_pk=%s", (source_pk,)).fetchone()
    legend = conn.execute(
        "SELECT * FROM flood.class_statistics WHERE run_pk=%s ORDER BY class_id", (source_pk,)
    ).fetchall()
    bounds = [legend[0]["lower_bound"], *[row["upper_bound"] for row in legend]]
    affine = Affine.translation(400000, 5700000) @ Affine.rotation(rotation) @ Affine.scale(30, -30)
    prepared, records = make_cogs(root / name, shape, f"EPSG:{epsg}", affine, bounds, seed)
    grid = prepared["grid"]
    grid_hash = grid_sha256(grid["crs"], grid["transform"], grid["shape"])
    conn.execute(
        """INSERT INTO flood.grids
        (data_kind,city_id,grid_id,grid_sha256,definition,footprint)
        VALUES ('synthetic_test','petropavl',%s,%s,%s,
            ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s),4326)))""",
        (name, grid_hash, Jsonb(grid), Jsonb(footprint(grid))),
    )
    values = {
        key: value
        for key, value in original.items()
        if key not in {"run_pk", "created_at", "valid_area_m2"}
    }
    metadata = {
        "maps": {
            "experiment": {"data_kind": "synthetic_test", "scope": "rendering_fixture"},
            "artifact_notice": "SYNTHETIC SOFTWARE TEST; not model predictions",
        },
        "shap": None,
        "training": {},
    }
    values.update(
        run_id=name,
        grid_id=name,
        grid_sha256=grid_hash,
        domain_cells=prepared["domain"],
        valid_cells=prepared["valid"],
        pixel_area_m2=900,
        metadata=metadata,
        input_versions={"notice": "TG26 synthetic rendering fixture"},
        shap_manifest_sha256=None,
        bundle_sha256=hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest(),
    )
    query = sql.SQL("INSERT INTO flood.runs ({}) VALUES ({}) RETURNING run_pk").format(
        sql.SQL(",").join(map(sql.Identifier, values)),
        sql.SQL(",").join(sql.Placeholder() for _ in values),
    )
    pk = conn.execute(
        query, [Jsonb(v) if isinstance(v, dict) else v for v in values.values()]
    ).fetchone()["run_pk"]
    for row, count in zip(legend, prepared["counts"], strict=True):
        saved = {
            **row,
            "run_pk": pk,
            "pixel_count": count,
            "area_m2": count * 900,
            "share_valid_area": count / prepared["valid"],
        }
        conn.execute(
            sql.SQL("INSERT INTO flood.class_statistics ({}) VALUES ({})").format(
                sql.SQL(",").join(map(sql.Identifier, saved)),
                sql.SQL(",").join(sql.Placeholder() for _ in saved),
            ),
            tuple(saved.values()),
        )
    for record in records:
        conn.execute(
            """INSERT INTO flood.assets
            (run_pk,bundle,filename,uri,sha256,size_bytes,role,unit,raster_metadata)
            VALUES (%s,'maps',%s,%s,%s,%s,%s,%s,%s)""",
            (
                pk,
                record["filename"],
                record["uri"],
                record["sha256"],
                record["size_bytes"],
                record["role"],
                record["unit"],
                Jsonb(record["raster_metadata"]),
            ),
        )
    return pk


@pytest.fixture(scope="session")
def tile_data(bundles: dict, tmp_path_factory: Any) -> dict[str, Any]:
    dsn = os.environ.get("TG26_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TG26_TEST_DATABASE_URL to a disposable *_test database")
    if (
        os.environ.get("TG26_ALLOW_SCHEMA_RESET") != "synthetic_test_only"
        or not conninfo_to_dict(dsn).get("dbname", "").endswith("_test")
        or conninfo_to_dict(dsn)["dbname"]
        in {
            conninfo_to_dict(os.environ.get(key, "")).get("dbname")
            for key in ("TG24_TEST_DATABASE_URL", "TG25_TEST_DATABASE_URL")
        }
    ):
        pytest.fail("TG26 requires a separate disposable *_test database and explicit reset guard")
    root = tmp_path_factory.mktemp("SYNTHETIC-TG26")
    reader, password = (
        "tg26_tile_reader",
        os.environ.get("TG26_READER_PASSWORD", "synthetic-ci-only-tiles"),
    )
    with connect(dsn) as conn:
        conn.execute("DROP SCHEMA IF EXISTS flood CASCADE")
        conn.commit()
        migrate(conn)
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (reader,)).fetchone():
            conn.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(reader), sql.Literal(password)
                )
            )
        original = ingest(
            conn,
            bundles["maps"],
            bundles["expected"],
            training_directory=bundles["training"],
            shap_directory=bundles["shap"],
        )
        ids = {"synthetic-tg22": original["run_pk"]}
        for name, shape, epsg, rotation, seed in (
            ("synthetic-large-utm42", (4096, 4096), 32642, 0, 26),
            ("synthetic-rotated-utm39", (2048, 3072), 32639, 8, 27),
        ):
            ids[name] = register_scene(
                conn, original["run_pk"], root, name, shape, epsg, rotation, seed
            )
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA flood TO {}").format(sql.Identifier(reader)))
        conn.execute(
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA flood TO {}").format(
                sql.Identifier(reader)
            )
        )
        conn.commit()
        runs = {
            name: conn.execute(
                RUN_SQL,
                (
                    "synthetic_test",
                    "petropavl",
                    "petropavl",
                    "synthetic-maps-v1" if name == "synthetic-tg22" else name,
                    "synthetic-maps-v1" if name == "synthetic-tg22" else name,
                ),
            ).fetchone()
            for name in ids
        }
    settings = Settings(
        database_url=make_conninfo(dsn, user=reader, password=password),
        raster_roots=[root, bundles["maps"].parent],
        allow_synthetic=True,
        cors_origins=["https://frontend.example"],
    )
    point = Transformer.from_crs(32642, 4326, always_xy=True).transform(400015, 5699985)
    report = os.environ.get("TG26_LOCAL_FIXTURE_REPORT")
    if report:
        Path(report).write_text(
            json.dumps({"root": str(root), "runs": list(ids), "point": point}), encoding="utf-8"
        )
    return {
        "root": root,
        "settings": settings,
        "runs": runs,
        "owner_dsn": dsn,
        "point": point,
        "bundles": bundles,
    }


@pytest.fixture(scope="session")
def tile_http(tile_data: dict) -> Iterator[tuple]:
    app = create_app(tile_data["settings"])
    with legacy.serve(app) as url, httpx.Client(base_url=url, timeout=15) as client:
        yield client, app


@pytest.fixture
def tile_owner(tile_data: dict) -> Iterator[Connection]:
    with connect(tile_data["owner_dsn"]) as conn:
        yield conn
        conn.rollback()


@pytest.fixture
def tile_process() -> Any:
    return serve_tile_process


@pytest.fixture
def tile_context_factory(tile_http: tuple, tile_owner: Connection) -> Any:
    def create(run_id: str, layer: str = "classes") -> Any:
        from src.api.tiles.schemas import TileQuery

        service: TileService = tile_http[1].state.tile_service
        query = TileQuery(run_id=run_id, data_kind="synthetic_test", layer=layer)
        return service.context(tile_owner, "petropavl", query), query

    return create
