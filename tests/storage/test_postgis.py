"""Real PostGIS integration tests; only explicitly labelled synthetic fixtures."""

import json
import shutil
import uuid

import psycopg
import pytest
from conftest import boundary_feature, collection, resign
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from shapely.geometry import box, mapping
from src.storage.artifacts import read_json
from src.storage.benchmark import benchmark
from src.storage.boundaries import ingest_boundaries
from src.storage.database import MIGRATIONS, connect, migrate
from src.storage.ingest import ingest
from src.storage.queries import boundary_results, locate, results, shap_statistics

pytestmark = pytest.mark.postgis


def test_clean_migration_repeat_drift_and_transactional_rollback(database_dsn, tmp_path):
    name = "tg24_synthetic_" + uuid.uuid4().hex
    args = conninfo_to_dict(database_dsn)
    with connect(database_dsn) as admin:
        admin.autocommit = True
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
        try:
            with psycopg.connect(
                **{**args, "dbname": name}, row_factory=psycopg.rows.dict_row
            ) as conn:
                assert migrate(conn) == ["001_initial.sql"]
                assert migrate(conn) == []
                assert conn.execute("SELECT count(*) AS n FROM flood.cities").fetchone()["n"] == 4
                conn.commit()
                migration_dir = tmp_path / "migrations"
                shutil.copytree(MIGRATIONS, migration_dir)
                original = migration_dir / "001_initial.sql"
                original.write_bytes(original.read_bytes() + b"\n-- drift")
                with pytest.raises(ValueError, match="drift"):
                    migrate(conn, migration_dir)
                original.write_bytes((MIGRATIONS / "001_initial.sql").read_bytes())
                (migration_dir / "002_failure.sql").write_text(
                    "CREATE TABLE flood.should_rollback(id int); SELECT 1/0;"
                )
                with pytest.raises(psycopg.errors.DivisionByZero):
                    migrate(conn, migration_dir)
                assert (
                    conn.execute("SELECT to_regclass('flood.should_rollback') AS t").fetchone()["t"]
                    is None
                )
                assert (
                    conn.execute("SELECT count(*) AS n FROM flood.schema_migrations").fetchone()[
                        "n"
                    ]
                    == 1
                )
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def test_boundary_idempotence_versions_and_conflict(db):
    initial = boundary_feature()
    first = ingest_boundaries(db, collection(initial))
    assert ingest_boundaries(db, collection(initial)) == first
    changed = boundary_feature(geometry=box(69, 54, 70.5, 55))
    with pytest.raises(ValueError, match="conflict"):
        ingest_boundaries(db, collection(changed))
    changed["properties"]["version"] = "synthetic-v2"
    assert ingest_boundaries(db, collection(changed)) != first
    assert db.execute("SELECT count(*) AS n FROM flood.boundaries").fetchone()["n"] == 2


def test_point_inside_boundary_outside_overlap_and_missing(db):
    ingest_boundaries(
        db,
        collection(
            boundary_feature(kind="city", code="synthetic-city", geometry=box(68, 53, 71, 56)),
            boundary_feature(code="north", geometry=box(69, 54, 70, 55)),
            boundary_feature(code="east", geometry=box(70, 54, 71, 55)),
        ),
    )

    def query(x, y, **kwargs):
        return locate(
            db, x, y, boundary_version="synthetic-v1", data_kind="synthetic_test", **kwargs
        )

    inside = query(69.5, 54.5)
    assert inside["status"] == "inside" and len(inside["matches"]) == 2
    assert query(69, 54.5)["status"] == "boundary"
    shared = query(70, 54.5)
    assert shared["status"] == "ambiguous" and len(shared["matches"]) == 3
    assert query(0, 0)["status"] == "outside"
    assert locate(db, 69.5, 54.5, boundary_version="synthetic-v1")["status"] == "missing_boundaries"
    ingest_boundaries(
        db, collection(boundary_feature(code="overlap", geometry=box(69.2, 54.2, 69.8, 54.8)))
    )
    assert query(69.5, 54.5)["status"] == "ambiguous"


@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]},
        {"type": "Polygon", "coordinates": []},
        mapping(box(200, 0, 201, 1)),
    ],
)
def test_database_geometry_constraints(db, geometry):
    with pytest.raises(psycopg.Error), db.transaction():
        db.execute(
            """INSERT INTO flood.boundaries
            (city_id,data_kind,boundary_kind,admin_code,name,version,source_uri,source_sha256,
             license,geometry_sha256,geom)
            VALUES ('petropavl','synthetic_test','district','bad','bad','bad','urn:test',
             repeat('0',64),'fixture',repeat('0',64),
             ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s),4326)))""",
            (json.dumps(geometry),),
        )


def test_ingest_actual_maps_shap_no_duplicates_and_fk(db, bundles, monkeypatch):
    import joblib

    monkeypatch.setattr(joblib, "load", lambda *a, **k: pytest.fail("untrusted joblib loaded"))
    initial = ingest(
        db,
        bundles["maps"],
        bundles["expected"],
        training_directory=bundles["training"],
        shap_directory=bundles["shap"],
    )
    assert initial["inserted"]
    db.execute("SET CONSTRAINTS ALL IMMEDIATE")
    repeated = ingest(
        db,
        bundles["maps"],
        bundles["expected"],
        training_directory=bundles["training"],
        shap_directory=bundles["shap"],
    )
    assert repeated == {"run_pk": initial["run_pk"], "inserted": False}
    rows = results(db, "petropavl", data_kind="synthetic_test")
    assert len(rows) == 1 and len(rows[0]["classes"]) == 5
    assert results(db, "petropavl") == []
    assert len(shap_statistics(db, initial["run_pk"], data_kind="synthetic_test")) == 2
    assert shap_statistics(db, initial["run_pk"]) == []
    assert db.execute("SELECT count(*) AS n FROM flood.runs").fetchone()["n"] == 1
    assert db.execute("SELECT count(*) AS n FROM flood.grids").fetchone()["n"] == 1
    assert not db.execute("SELECT EXISTS(SELECT 1 FROM flood.boundaries) AS ok").fetchone()["ok"]
    with pytest.raises(psycopg.errors.ForeignKeyViolation), db.transaction():
        db.execute(
            "UPDATE flood.runs SET split_id=repeat('1',64) WHERE run_pk=%s", (initial["run_pk"],)
        )


def test_ingest_administrative_shap_and_missing_area(db, bundles):
    from pyproj import Transformer
    from shapely.ops import transform

    projected = box(400000, 5699820, 400120, 5700000)
    wgs84 = transform(Transformer.from_crs(32642, 4326, always_xy=True).transform, projected)
    ids = ingest_boundaries(
        db,
        collection(
            boundary_feature(code="synthetic-raster-north", geometry=wgs84),
            boundary_feature(code="synthetic-outside", geometry=box(0, 0, 1, 1)),
        ),
    )
    run = ingest(
        db,
        bundles["maps"],
        bundles["expected"],
        training_directory=bundles["training"],
        shap_directory=bundles["shap"],
        boundary_version="synthetic-v1",
    )
    rows = shap_statistics(db, run["run_pk"], data_kind="synthetic_test", boundary_id=ids[0])
    assert rows[0]["valid_cells"] == 24 and rows[0]["valid_area_m2"] == 21600
    classes = boundary_results(db, run["run_pk"], ids[0], data_kind="synthetic_test")
    assert len(classes) == 5 and sum(c["pixel_count"] for c in classes) == 24
    assert sum(c["area_m2"] for c in classes) == 21600
    assert boundary_results(db, run["run_pk"], ids[0]) == []
    empty = shap_statistics(db, run["run_pk"], data_kind="synthetic_test", boundary_id=ids[1])
    assert empty[0]["valid_cells"] == 0 and empty[0]["signed_mean"] is None
    empty_classes = boundary_results(db, run["run_pk"], ids[1], data_kind="synthetic_test")
    assert len(empty_classes) == 5 and all(c["share_valid_area"] is None for c in empty_classes)
    db.execute("SET CONSTRAINTS ALL IMMEDIATE")
    with pytest.raises(psycopg.Error), db.transaction():
        db.execute(
            "UPDATE flood.shap_summaries SET data_kind='real' WHERE run_pk=%s", (run["run_pk"],)
        )


def test_ingestion_failure_rolls_back_every_table(db, bundles, monkeypatch):
    import src.storage.ingest as module

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic fault after run and class INSERTs")

    monkeypatch.setattr(module, "_assets", fail)
    with pytest.raises(RuntimeError, match="synthetic fault"):
        ingest(db, bundles["maps"], bundles["expected"], training_directory=bundles["training"])
    for table in ("models", "grids", "runs", "classifications", "class_statistics", "assets"):
        assert (
            db.execute(
                sql.SQL("SELECT count(*) AS n FROM flood.{}").format(sql.Identifier(table))
            ).fetchone()["n"]
            == 0
        )


def test_version_history_and_conflicting_reimport(db, bundles, tmp_path):
    first = ingest(db, bundles["maps"], bundles["expected"], training_directory=bundles["training"])
    with pytest.raises(ValueError, match="version conflict"):
        ingest(
            db,
            bundles["maps"],
            bundles["expected"],
            training_directory=bundles["training"],
            shap_directory=bundles["shap"],
        )
    target = tmp_path / "version2"
    shutil.copytree(bundles["maps"], target)
    metadata = read_json(target / "metadata.json")
    metadata["run_id"] = "synthetic-maps-v2"
    (target / "metadata.json").write_text(json.dumps(metadata))
    resign(target)
    second = ingest(db, target, bundles["expected"], training_directory=bundles["training"])
    assert first["run_pk"] != second["run_pk"]
    db.execute("SET CONSTRAINTS ALL IMMEDIATE")
    assert len(results(db, "petropavl", data_kind="synthetic_test")) == 2
    assert (
        len(results(db, "petropavl", data_kind="synthetic_test", run_id="synthetic-maps-v1")) == 1
    )


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE flood.class_statistics SET pixel_count=pixel_count+1 WHERE class_id=1",
        "UPDATE flood.class_statistics SET area_m2=area_m2+100 WHERE class_id=1",
        "UPDATE flood.class_statistics SET share_valid_area=0.999 WHERE class_id=1",
        "DELETE FROM flood.class_statistics WHERE class_id=1",
        "UPDATE flood.class_statistics SET class_id=6 WHERE class_id=1",
        "UPDATE flood.runs SET grid_sha256=repeat('7',64)",
        "UPDATE flood.runs SET pixel_area_m2='NaN'::float8",
        "UPDATE flood.runs SET data_kind='unmarked'",
        "UPDATE flood.class_statistics SET lower_bound=0.001 WHERE class_id=1",
        "UPDATE flood.class_statistics SET name='incorrect' WHERE class_id=1",
    ],
)
def test_database_consistency_constraints(db, bundles, statement):
    ingest(db, bundles["maps"], bundles["expected"], training_directory=bundles["training"])
    db.execute("SET CONSTRAINTS ALL IMMEDIATE")
    with pytest.raises(psycopg.Error), db.transaction():
        db.execute(statement)


def test_synthetic_benchmark_and_gist_plan(db):
    report = benchmark(db, districts=10000, queries=100)
    assert report["median_ms"] > 0 and report["maximum_ms"] >= report["p95_ms"]
    assert "boundaries_geom_gist" in json.dumps(report["explain_analyze"])
    assert db.execute("SELECT count(*) AS n FROM flood.boundaries").fetchone()["n"] == 0


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM flood.shap_contributions WHERE feature_id='test_signal'",
        "UPDATE flood.shap_contributions SET signed_mean=NULL,mean_absolute=NULL",
        "UPDATE flood.shap_summaries SET mean_score=0.123",
        "UPDATE flood.shap_summaries SET valid_area_m2=valid_area_m2+100",
        "UPDATE flood.shap_contributions SET feature_id='invented' WHERE feature_id='test_signal'",
    ],
)
def test_shap_database_integrity(db, bundles, statement):
    ingest(
        db,
        bundles["maps"],
        bundles["expected"],
        training_directory=bundles["training"],
        shap_directory=bundles["shap"],
    )
    db.execute("SET CONSTRAINTS ALL IMMEDIATE")
    with pytest.raises(psycopg.Error), db.transaction():
        db.execute(statement)


def test_boundary_classes_without_shap_and_deferred_integrity(db, bundles):
    from pyproj import Transformer
    from shapely.ops import transform

    geometry = transform(
        Transformer.from_crs(32642, 4326, always_xy=True).transform,
        box(400000, 5699820, 400120, 5700000),
    )
    ids = ingest_boundaries(db, collection(boundary_feature(geometry=geometry)))
    run = ingest(
        db,
        bundles["maps"],
        bundles["expected"],
        training_directory=bundles["training"],
        boundary_version="synthetic-v1",
    )
    db.execute("SET CONSTRAINTS ALL IMMEDIATE")
    assert len(boundary_results(db, run["run_pk"], ids[0], data_kind="synthetic_test")) == 5
    with pytest.raises(psycopg.Error), db.transaction():
        db.execute("DELETE FROM flood.boundary_classes WHERE class_id=1")


def test_concurrent_ingestion_is_idempotent(database_dsn, bundles):
    from concurrent.futures import ThreadPoolExecutor

    name = "tg24_synthetic_" + uuid.uuid4().hex
    args = conninfo_to_dict(database_dsn)
    with connect(database_dsn) as admin:
        admin.autocommit = True
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
        try:
            dsn = psycopg.conninfo.make_conninfo(**{**args, "dbname": name})
            with connect(dsn) as conn:
                migrate(conn)

            def load():
                with connect(dsn) as conn:
                    return ingest(
                        conn,
                        bundles["maps"],
                        bundles["expected"],
                        training_directory=bundles["training"],
                    )

            with ThreadPoolExecutor(max_workers=2) as executor:
                outcomes = list(executor.map(lambda _: load(), range(2)))
            assert sorted(o["inserted"] for o in outcomes) == [False, True]
            assert len({o["run_pk"] for o in outcomes}) == 1
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
