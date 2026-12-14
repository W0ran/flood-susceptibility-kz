"""TG-25 isolated database and actual loopback HTTP server, synthetic data only."""

import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import psycopg
import pytest
import uvicorn
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pyproj import Transformer
from shapely.geometry import box
from shapely.ops import transform
from src.api.config import Settings
from src.api.main import create_app
from src.storage.boundaries import ingest_boundaries
from src.storage.database import connect, migrate
from src.storage.ingest import ingest

spec = importlib.util.spec_from_file_location(
    "tg25_storage_fixtures", Path(__file__).parents[1] / "storage" / "conftest.py"
)
storage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(storage)
bundles = storage.bundles


@contextmanager
def serve(app):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    try:
        while not server.started:
            if time.monotonic() > deadline or not thread.is_alive():
                raise RuntimeError("HTTP test server did not start")
            time.sleep(0.01)
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(10)
        sock.close()
        assert not thread.is_alive(), "HTTP server failed to stop"


@contextmanager
def serve_process(settings):
    """Keep HTTP load generator and Uvicorn in separate Python processes/GILs."""
    env = os.environ.copy()
    env.pop("PGPASSWORD", None)
    for name, value in settings.model_dump(mode="json").items():
        if name == "database_url":
            value = settings.database_url.get_secret_value()
        env["FLOOD_API_" + name.upper()] = (
            json.dumps(value) if isinstance(value, (list, dict)) else str(value)
        )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "src.api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
            "--log-level",
            "critical",
        ],
        cwd=Path(__file__).parents[2],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20
        with httpx.Client(base_url=url, timeout=2) as client:
            while True:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("Benchmark Uvicorn process failed to start")
                try:
                    if client.get("/ready").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.05)
        yield url
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def clone_run(conn, source, *, city="oral", run_id="synthetic-oral", metadata=None):
    """Explicit synthetic DB fixture, never a scientific output or real city model."""
    from psycopg.types.json import Jsonb

    run = conn.execute("SELECT * FROM flood.runs WHERE run_pk=%s", (source,)).fetchone()
    conn.execute(
        """INSERT INTO flood.grids SELECT data_kind,%s,grid_id,grid_sha256,
        definition,footprint FROM flood.grids WHERE city_id=%s AND grid_id=%s
        ON CONFLICT DO NOTHING""",
        (city, run["city_id"], run["grid_id"]),
    )
    values = {k: v for k, v in run.items() if k not in {"run_pk", "created_at", "valid_area_m2"}}
    values.update(city_id=city, run_id=run_id)
    if metadata is not None:
        values["metadata"] = metadata
    # Unique synthetic fixture fingerprint, not a TG-22 publication hash.
    import hashlib

    values["bundle_sha256"] = hashlib.sha256(f"SYNTHETIC:{city}:{run_id}".encode()).hexdigest()
    query = sql.SQL("INSERT INTO flood.runs ({}) VALUES ({}) RETURNING run_pk").format(
        sql.SQL(",").join(map(sql.Identifier, values)),
        sql.SQL(",").join(sql.Placeholder() for _ in values),
    )
    pk = conn.execute(
        query, [Jsonb(v) if isinstance(v, dict) else v for v in values.values()]
    ).fetchone()["run_pk"]
    conn.execute(
        """INSERT INTO flood.class_statistics SELECT %s,class_id,name,lower_bound,
        upper_bound,lower_inclusive,upper_inclusive,colour,pixel_count,area_m2,share_valid_area
        FROM flood.class_statistics WHERE run_pk=%s""",
        (pk, source),
    )
    conn.execute(
        """INSERT INTO flood.assets SELECT %s,bundle,filename,uri,sha256,size_bytes,
        role,unit,raster_metadata FROM flood.assets WHERE run_pk=%s""",
        (pk, source),
    )
    return pk


@pytest.fixture(scope="session")
def api_data(bundles):
    dsn = os.environ.get("TG25_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("TG25_TEST_DATABASE_URL must point to a separate disposable *_test DB")
    info = conninfo_to_dict(dsn)
    if os.environ.get("TG25_ALLOW_SCHEMA_RESET") != "synthetic_test_only" or not info.get(
        "dbname", ""
    ).endswith("_test"):
        pytest.fail("Refusing to reset a database without TG-25 test guard")
    reader = "tg25_http_reader"
    password = os.environ.get("TG25_READER_PASSWORD", "synthetic-ci-reader-only")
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
        projector = Transformer.from_crs(32642, 4326, always_xy=True)
        features = [
            storage.boundary_feature(
                code="synthetic-north",
                geometry=transform(projector.transform, box(400000, 5699820, 400120, 5700000)),
            ),
            storage.boundary_feature(
                code="synthetic-south",
                geometry=transform(projector.transform, box(400000, 5699640, 400120, 5699820)),
            ),
            storage.boundary_feature(code="synthetic-empty", geometry=box(0, 0, 1, 1)),
        ]
        ids = ingest_boundaries(conn, storage.collection(*features))
        result = ingest(
            conn,
            bundles["maps"],
            bundles["expected"],
            training_directory=bundles["training"],
            shap_directory=bundles["shap"],
            boundary_version="synthetic-v1",
        )
        other = clone_run(conn, result["run_pk"])
        # The synthetic Oral copy reuses the exact stored domain aggregates, not invented values.
        other_summary = conn.execute(
            """INSERT INTO flood.shap_summaries
            (run_pk,city_id,data_kind,boundary_id,scope,output_space,domain_cells,valid_cells,
             valid_area_m2,mean_base,mean_score,provenance)
            SELECT %s,'oral',data_kind,NULL,scope,output_space,domain_cells,valid_cells,
                   valid_area_m2,mean_base,mean_score,provenance
            FROM flood.shap_summaries WHERE run_pk=%s AND boundary_id IS NULL
            RETURNING summary_id""",
            (other, result["run_pk"]),
        ).fetchone()["summary_id"]
        conn.execute(
            """INSERT INTO flood.shap_contributions
            SELECT %s,c.feature_id,c.signed_mean,c.mean_absolute,c.unit
            FROM flood.shap_contributions c JOIN flood.shap_summaries s USING(summary_id)
            WHERE s.run_pk=%s AND s.boundary_id IS NULL""",
            (other_summary, result["run_pk"]),
        )
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA flood TO {}").format(sql.Identifier(reader)))
        conn.execute(
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA flood TO {}").format(
                sql.Identifier(reader)
            )
        )
        conn.commit()
        hashes = [
            r["bundle_sha256"]
            for r in conn.execute("SELECT bundle_sha256 FROM flood.runs ORDER BY run_pk").fetchall()
        ]
    reader_dsn = make_conninfo(dsn, user=reader, password=password)
    settings = Settings(
        database_url=reader_dsn,
        allow_synthetic=True,
        raster_roots=[bundles["maps"].parent],
        cors_origins=["https://frontend.example"],
        comparison_protocols=[
            {
                "id": "synthetic-software-fixture-v1",
                "data_kind": "synthetic_test",
                "approval_reference": "SYNTHETIC SOFTWARE TEST ONLY",
                "bundle_sha256": hashes,
            }
        ],
    )
    return {
        "settings": settings,
        "owner_dsn": dsn,
        "reader_dsn": reader_dsn,
        "bundles": bundles,
        "ids": ids,
        "run_pk": result["run_pk"],
        "other_pk": other,
        "point": projector.transform(400015, 5699985),
        "second_point": projector.transform(400105, 5699655),
    }


@pytest.fixture(scope="session")
def http_api(api_data):
    app = create_app(api_data["settings"])
    with serve(app) as url, httpx.Client(base_url=url, timeout=10) as client:
        yield client, app


@pytest.fixture
def owner(api_data):
    with psycopg.connect(api_data["owner_dsn"], row_factory=psycopg.rows.dict_row) as conn:
        yield conn
        conn.rollback()
