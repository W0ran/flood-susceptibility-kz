import hashlib
import importlib.util
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
import rasterio
import yaml
from affine import Affine
from psycopg import Connection, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb
from pyproj import Transformer
from shapely.geometry import box
from shapely.ops import transform
from src.api.config import Settings
from src.api.main import create_app
from src.model.random_forest import grid_sha256
from src.storage.artifacts import footprint
from src.storage.boundaries import boundary_zones, ingest_boundaries
from src.storage.database import connect, migrate
from src.storage.ingest import ingest
from src.storage.zonal import store_classes


def load_fixtures(name: str, path: Path) -> Any:
    specification = importlib.util.spec_from_file_location(name, path)
    assert specification is not None and specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


tile_fixtures = load_fixtures("tg28_tile_fixtures", Path(__file__).parents[1] / "tiles/conftest.py")
legacy = tile_fixtures.legacy
storage = legacy.storage


@pytest.fixture(scope="session")
def bundles(tmp_path_factory: Any) -> dict:
    x, y = Transformer.from_crs(4326, 32642, always_xy=True).transform(69.1326474, 54.8783972)
    return storage.make_bundles(tmp_path_factory, origin=(round(x) - 105, round(y) + 165))


def register_web_scene(
    conn: Connection, source_pk: int, root: Path, city: str, bbox: list[float], seed: int
) -> dict[str, Any]:
    original = conn.execute("SELECT * FROM flood.runs WHERE run_pk=%s", (source_pk,)).fetchone()
    legend = conn.execute(
        "SELECT * FROM flood.class_statistics WHERE run_pk=%s ORDER BY class_id", (source_pk,)
    ).fetchall()
    lon, lat = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    epsg = 32600 + int((lon + 180) / 6) + 1
    crs = f"EPSG:{epsg}"
    easting, northing = Transformer.from_crs(4326, epsg, always_xy=True).transform(lon, lat)
    affine = Affine.translation(easting - 15360, northing + 15360) @ Affine.scale(30, -30)
    name = "synthetic-web-" + city
    bounds = [legend[0]["lower_bound"], *[entry["upper_bound"] for entry in legend]]
    prepared, records = tile_fixtures.make_cogs(
        root / name, (1024, 1024), crs, affine, bounds, seed
    )
    grid = prepared["grid"]
    fingerprint = grid_sha256(crs, grid["transform"], grid["shape"])
    conn.execute(
        """INSERT INTO flood.grids
        (data_kind,city_id,grid_id,grid_sha256,definition,footprint)
        VALUES ('synthetic_test',%s,%s,%s,%s,
        ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s),4326)))""",
        (city, name, fingerprint, Jsonb(grid), Jsonb(footprint(grid))),
    )
    values = {
        key: value
        for key, value in original.items()
        if key not in {"run_pk", "created_at", "valid_area_m2"}
    }
    values.update(
        city_id=city,
        run_id=name,
        grid_id=name,
        grid_sha256=fingerprint,
        domain_cells=prepared["domain"],
        valid_cells=prepared["valid"],
        pixel_area_m2=900,
        metadata={
            "maps": {
                "experiment": {"data_kind": "synthetic_test", "scope": "web_rendering_fixture"},
                "artifact_notice": "SYNTHETIC SOFTWARE TEST; not model predictions",
            },
            "shap": None,
            "training": {},
        },
        input_versions={"notice": "TG28 SYNTHETIC SOFTWARE TEST"},
        shap_manifest_sha256=None,
        bundle_sha256=hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest(),
    )
    pk = conn.execute(
        sql.SQL("INSERT INTO flood.runs ({}) VALUES ({}) RETURNING run_pk").format(
            sql.SQL(",").join(map(sql.Identifier, values)),
            sql.SQL(",").join(sql.Placeholder() for _ in values),
        ),
        [Jsonb(value) if isinstance(value, dict) else value for value in values.values()],
    ).fetchone()["run_pk"]
    for row, count in zip(legend, prepared["counts"], strict=True):
        conn.execute(
            """INSERT INTO flood.class_statistics
            (run_pk,class_id,name,lower_bound,upper_bound,lower_inclusive,upper_inclusive,
             colour,pixel_count,area_m2,share_valid_area)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                pk,
                *[
                    row[key]
                    for key in (
                        "class_id",
                        "name",
                        "lower_bound",
                        "upper_bound",
                        "lower_inclusive",
                        "upper_inclusive",
                        "colour",
                    )
                ],
                count,
                count * 900,
                count / prepared["valid"],
            ),
        )
    for record in records:
        conn.execute(
            """INSERT INTO flood.assets
            (run_pk,bundle,filename,uri,sha256,size_bytes,role,unit,raster_metadata)
            VALUES (%s,'maps',%s,%s,%s,%s,%s,%s,%s)""",
            (
                pk,
                *[
                    record[key]
                    for key in (
                        "filename",
                        "uri",
                        "sha256",
                        "size_bytes",
                        "role",
                        "unit",
                    )
                ],
                Jsonb(record["raster_metadata"]),
            ),
        )
    projector = Transformer.from_crs(epsg, 4326, always_xy=True)
    features = []
    for boundary_version in ("synthetic-web-v1", "synthetic-web-v2"):
        for code, geometry in (
            ("north", box(easting - 15360, northing, easting + 15360, northing + 15360)),
            ("south", box(easting - 15360, northing - 15360, easting + 15360, northing)),
            ("empty", box(easting + 50000, northing + 50000, easting + 50100, northing + 50100)),
        ):
            features.append(
                storage.boundary_feature(
                    city_id=city,
                    code=f"synthetic-{city}-{code}",
                    name=f"SYNTHETIC {code.upper()} · {city}",
                    version=boundary_version,
                    geometry=transform(projector.transform, geometry),
                    source_uri="urn:synthetic:tg28",
                    license="synthetic software fixture",
                )
            )
    ingest_boundaries(conn, storage.collection(*features))
    for boundary_version in ("synthetic-web-v1", "synthetic-web-v2"):
        zones, identities = boundary_zones(conn, city, "synthetic_test", boundary_version, crs)
        store_classes(conn, pk, city, "synthetic_test", root / name, zones, identities)
    return {"run_id": name, "city": city, "shape": [1024, 1024], "crs": crs, "point": [lon, lat]}


@pytest.fixture(scope="session")
def web_data(bundles: dict, tmp_path_factory: Any) -> dict[str, Any]:
    dsn = os.environ.get("TG28_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TG28_TEST_DATABASE_URL to a separate disposable *_test database")
    database = conninfo_to_dict(dsn).get("dbname", "")
    if os.environ.get("TG28_ALLOW_SCHEMA_RESET") != "synthetic_test_only" or not database.endswith(
        "_test"
    ):
        pytest.fail("Refusing to reset database without TG28 synthetic test guard")
    for name in ("TG24_TEST_DATABASE_URL", "TG25_TEST_DATABASE_URL", "TG26_TEST_DATABASE_URL"):
        other = os.environ.get(name)
        if other and conninfo_to_dict(other).get("dbname") == database:
            pytest.fail("TG28 requires a distinct disposable database")
    root = tmp_path_factory.mktemp("SYNTHETIC-TG28")
    reader = "tg28_web_reader"
    password = os.environ.get("TG28_READER_PASSWORD", "synthetic-ci-web-only")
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
        settings = yaml.safe_load((Path(__file__).parents[2] / "config/cities.yaml").read_text())
        scenes = [
            register_web_scene(
                conn, original["run_pk"], root, city, item["urban_bbox"], 280 + index
            )
            for index, (city, item) in enumerate(settings["cities"].items())
        ]
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA flood TO {}").format(sql.Identifier(reader)))
        conn.execute(
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA flood TO {}").format(
                sql.Identifier(reader)
            )
        )
        conn.commit()
    with rasterio.open(bundles["maps"] / "valid.tif") as source:
        row, column = np.argwhere(source.read(1) == 1)[0]
        point = Transformer.from_crs(source.crs, 4326, always_xy=True).transform(
            *(source.transform @ (int(column) + 0.5, int(row) + 0.5))
        )
    return {
        "settings": Settings(
            database_url=make_conninfo(dsn, user=reader, password=password),
            raster_roots=[root, bundles["maps"].parent],
            allow_synthetic=True,
        ),
        "owner_dsn": dsn,
        "root": root,
        "scenes": scenes,
        "point": point,
    }


@pytest.fixture(scope="session")
def web_http(web_data: dict) -> Iterator[tuple[str, httpx.Client]]:
    with (
        legacy.serve(create_app(web_data["settings"])) as url,
        httpx.Client(base_url=url, timeout=20) as client,
    ):
        yield url, client
