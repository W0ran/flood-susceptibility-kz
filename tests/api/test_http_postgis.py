"""Actual HTTP + read-only PostgreSQL + ingested TG-22 synthetic COGs."""

import copy
import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path

import httpx
import numpy as np
import psycopg
import pytest
import rasterio
from conftest import clone_run, serve, serve_process
from psycopg.types.json import Jsonb
from src.api.benchmark import benchmark
from src.api.database import Database
from src.api.main import create_app
from src.api.schemas import Comparison, Explain, Summary
from src.api.services import RUN_SQL, comparison_signature

pytestmark = pytest.mark.postgis
KIND = "data_kind=synthetic_test"
SELECT = "city=petropavl&run_id=synthetic-maps-v1&" + KIND


@contextmanager
def changed(conn, table, column, identity, value):
    from psycopg import sql

    condition = sql.SQL(" AND ").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in identity)
    get = sql.SQL("SELECT {} FROM flood.{} WHERE {}").format(
        sql.Identifier(column), sql.Identifier(table), condition
    )
    old = conn.execute(get, tuple(identity.values())).fetchone()[column]
    update = sql.SQL("UPDATE flood.{} SET {}=%s WHERE {}").format(
        sql.Identifier(table), sql.Identifier(column), condition
    )

    def write(v):
        conn.execute(update, (Jsonb(v) if isinstance(v, dict) else v, *identity.values()))
        conn.commit()

    write(value)
    try:
        yield
    finally:
        write(old)


def explain_path(point):
    lon, lat = point
    return f"/api/v1/explain?{SELECT}&lon={lon}&lat={lat}&boundary_version=synthetic-v1"


def test_real_results_absent(http_api):
    client, _ = http_api
    rows = client.get("/api/v1/cities").json()
    assert {c["id"] for c in rows} == {"petropavl", "oral", "kulsary", "atyrau"}
    assert all(c["status"] == "no_results" and c["results"] == [] for c in rows)
    for path in (
        "/api/v1/summary?city=petropavl",
        "/api/v1/explain?lat=51&lon=69",
        "/api/v1/compare?cities=petropavl,oral",
        "/api/v1/export/petropavl",
    ):
        response = client.get(path)
        assert response.status_code == 404, response.text
        assert response.json()["error"]["code"] == "no_results"


def test_versions_summary_and_district(http_api, api_data):
    client, _ = http_api
    cities = client.get("/api/v1/cities?" + KIND).json()
    city = next(c for c in cities if c["id"] == "petropavl")
    assert city["results"][0]["run_id"] in city["shap_run_ids"]
    assert (
        next(c for c in cities if c["id"] == "petropavl")["results"][0]["data_kind"]
        == "synthetic_test"
    )
    response = client.get("/api/v1/summary?" + SELECT)
    assert response.status_code == 200, response.text
    result = Summary.model_validate(response.json())
    assert result.scope == "analysis_domain" and result.boundary is None
    assert len(result.classes) == 5 and result.valid_cells == 48
    assert sum(c.pixel_count for c in result.classes) == result.valid_cells
    assert sum(c.area_m2 for c in result.classes) == result.valid_area_m2 == 43200
    assert sum(c.share_valid_area for c in result.classes) == pytest.approx(1)
    for field in ("model_id", "split_id", "grid_sha256", "classification_id"):
        assert len(getattr(result.version, field)) == 64
    district = client.get(f"/api/v1/summary?{SELECT}&boundary_id={api_data['ids'][0]}")
    assert district.status_code == 200, district.text
    district = Summary.model_validate(district.json())
    assert district.scope == "administrative" and district.valid_cells == 24
    assert district.valid_area_m2 == 21600 and district.boundary.version == "synthetic-v1"
    empty = client.get(f"/api/v1/summary?{SELECT}&boundary_id={api_data['ids'][2]}").json()
    assert empty["valid_cells"] == 0 and empty["high_very_high_share"] is None
    assert all(c["share_valid_area"] is None for c in empty["classes"])
    assert client.get(f"/api/v1/summary?{SELECT}&boundary_id=999999").status_code == 404
    assert client.get("/api/v1/summary?city=oral&run_id=missing&" + KIND).status_code == 404


def test_exact_pixel_shap_not_district_mean(http_api, api_data):
    client, _ = http_api
    values = []
    for point, expected_cell in ((api_data["point"], (0, 0)), (api_data["second_point"], (11, 3))):
        response = client.get(explain_path(point))
        assert response.status_code == 200, response.text
        body = Explain.model_validate(response.json())
        assert (body.row, body.column) == expected_cell
        assert body.additivity_error <= body.additivity_tolerance
        assert body.base_value + sum(f.shap for f in body.factors) == pytest.approx(
            body.score, abs=body.additivity_tolerance
        )
        assert sum(f.share_percent for f in body.factors) == pytest.approx(100)
        assert all(f.importance == abs(f.shap) for f in body.factors)
        assert body.feature_order == ["test_signal", "test_aux"]
        assert [f.name for f in body.factors] == body.feature_order
        for factor in body.factors:
            assert factor.value_unit == "test_unit"
            with rasterio.open(api_data["bundles"]["maps"].parent / f"{factor.name}.tif") as src:
                assert factor.value == src.read(1)[expected_cell]
        assert str(api_data["bundles"]["maps"].parent) not in response.text
        assert body.boundary_status == "inside"
        with rasterio.open(api_data["bundles"]["maps"] / "rf_score.tif") as source:
            assert body.score == source.read(1)[expected_cell]
        for index, factor in enumerate(body.factors):
            with rasterio.open(api_data["bundles"]["shap"] / f"shap_{index:03d}.tif") as source:
                assert factor.shap == source.read(1)[expected_cell]
        values.append(body.score)
    assert values[0] != values[1]
    lon, lat = api_data["point"]
    auto = client.get(f"/api/v1/explain?lon={lon}&lat={lat}&{KIND}")
    assert auto.status_code == 409  # Two explicit synthetic grids overlap.
    assert client.get(f"/api/v1/explain?{SELECT}&lon=0&lat=0").status_code == 404


def test_every_synthetic_cell_over_http(http_api, api_data):
    from pyproj import Transformer

    projector = Transformer.from_crs(32642, 4326, always_xy=True)
    with rasterio.open(api_data["bundles"]["maps"] / "rf_score.tif") as source:
        scores = source.read(1)
        affine = source.transform
    for row in range(scores.shape[0]):
        for column in range(scores.shape[1]):
            point = projector.transform(*(affine * (column + 0.5, row + 0.5)))
            response = http_api[0].get(explain_path(point))
            assert response.status_code == 200, response.text
            body = response.json()
            assert (body["row"], body["column"]) == (row, column)
            assert body["score"] == scores[row, column]
            assert body["additivity_error"] <= body["additivity_tolerance"]


def test_compare_city_district_and_protocol(http_api, api_data):
    client, app = http_api
    response = client.get("/api/v1/compare?cities=petropavl,oral&" + KIND)
    assert response.status_code == 200, response.text
    assert Comparison.model_validate(response.json()).comparable
    ids = ",".join(str(i) for i in api_data["ids"][:2])
    response = client.get(f"/api/v1/compare?cities=petropavl,petropavl&boundary_ids={ids}&{KIND}")
    assert response.status_code == 200, response.text
    protocols = app.state.settings.comparison_protocols
    app.state.settings.comparison_protocols = []
    try:
        assert client.get("/api/v1/compare?cities=petropavl,oral&" + KIND).status_code == 409
    finally:
        app.state.settings.comparison_protocols = protocols
    for query in (
        "cities=oral",
        "cities=oral,oral",
        "cities=oral,astana",
        "cities=oral,,atyrau",
        "cities=oral,atyrau&runs=one",
        "cities=oral,atyrau&boundary_ids=1",
    ):
        assert client.get("/api/v1/compare?" + query + "&" + KIND).status_code == 422


@pytest.mark.parametrize("administrative", [False, True])
def test_compare_stored_shap_and_original_class_share(http_api, api_data, owner, administrative):
    cities = "petropavl,petropavl" if administrative else "petropavl,oral"
    boundary_ids = api_data["ids"][:2] if administrative else [None, None]
    query = f"/api/v1/compare?cities={cities}&{KIND}"
    if administrative:
        query += "&boundary_ids=" + ",".join(map(str, boundary_ids))
    response = http_api[0].get(query)
    assert response.status_code == 200, response.text
    comparison = Comparison.model_validate(response.json())
    for index, item in enumerate(comparison.items):
        assert item.city == item.version.city == cities.split(",")[index]
        assert item.class_share.model_dump() == {
            key: item.classes[i].share_valid_area
            for i, key in enumerate(("very_low", "low", "moderate", "high", "very_high"))
        }
        assert sum(item.class_share.model_dump().values()) == pytest.approx(1)
        run_pk = api_data["run_pk"] if item.city == "petropavl" else api_data["other_pk"]
        saved = owner.execute(
            """SELECT s.*,c.feature_id,c.signed_mean,c.mean_absolute,c.unit
            FROM flood.shap_summaries s JOIN flood.shap_contributions c USING(summary_id)
            WHERE s.run_pk=%s AND s.boundary_id IS NOT DISTINCT FROM %s::bigint
            ORDER BY c.mean_absolute DESC,c.feature_id""",
            (run_pk, boundary_ids[index]),
        ).fetchall()
        assert item.shap_status == "available"
        stats = item.shap_statistics
        assert stats is not None
        assert stats.scope == item.scope
        assert stats.boundary_id == boundary_ids[index]
        for key in ("domain_cells", "valid_cells", "valid_area_m2", "mean_base", "mean_score"):
            assert getattr(stats, key) == saved[0][key]
        assert stats.valid_cells == item.valid_cells
        assert stats.valid_area_m2 == item.valid_area_m2
        assert [f.model_dump() for f in stats.features] == [
            {key: row[key] for key in ("feature_id", "signed_mean", "mean_absolute", "unit")}
            for row in saved
        ]
        # Independent raster oracle: mean(abs(phi)) must not become abs(mean(phi)).
        region = slice(index * 6, (index + 1) * 6) if administrative else slice(None)
        for filename, key in (("base.tif", "mean_base"), ("rf_score.tif", "mean_score")):
            with rasterio.open(api_data["bundles"]["shap"] / filename) as source:
                assert getattr(stats, key) == pytest.approx(
                    np.mean(source.read(1)[region], dtype="float64")
                )
        features = {f.feature_id: f for f in stats.features}
        for feature_index, name in enumerate(("test_signal", "test_aux")):
            with rasterio.open(
                api_data["bundles"]["shap"] / f"shap_{feature_index:03d}.tif"
            ) as source:
                pixels = source.read(1)[region]
            assert features[name].signed_mean == pytest.approx(np.mean(pixels, dtype="float64"))
            assert features[name].mean_absolute == pytest.approx(
                np.mean(np.abs(pixels), dtype="float64")
            )
            assert features[name].unit == "class_1_rf_score"
        assert stats.mean_base + sum(f.signed_mean for f in stats.features) == pytest.approx(
            stats.mean_score, abs=1e-6
        )
        if not administrative:
            assert any(f.mean_absolute > abs(f.signed_mean) + 1e-8 for f in stats.features)
    assert "provenance" not in response.text and "file:" not in response.text


@pytest.mark.parametrize("administrative", [False, True])
def test_compare_missing_aggregate_is_unavailable(http_api, api_data, owner, administrative):
    boundary_id = api_data["ids"][0] if administrative else None
    owner.execute(
        """CREATE TEMP TABLE saved_compare_shap AS SELECT * FROM flood.shap_summaries
        WHERE run_pk=%s AND boundary_id IS NOT DISTINCT FROM %s::bigint""",
        (api_data["run_pk"], boundary_id),
    )
    owner.execute("""CREATE TEMP TABLE saved_compare_phi AS SELECT c.*
        FROM flood.shap_contributions c JOIN saved_compare_shap s USING(summary_id)""")
    owner.execute("""DELETE FROM flood.shap_contributions
        WHERE summary_id IN (SELECT summary_id FROM saved_compare_shap)""")
    owner.execute("""DELETE FROM flood.shap_summaries
        WHERE summary_id IN (SELECT summary_id FROM saved_compare_shap)""")
    owner.commit()
    try:
        query = f"/api/v1/compare?cities=petropavl,oral&{KIND}"
        if administrative:
            ids = ",".join(map(str, api_data["ids"][:2]))
            query = f"/api/v1/compare?cities=petropavl,petropavl&boundary_ids={ids}&{KIND}"
        response = http_api[0].get(query)
        assert response.status_code == 200, response.text
        items = Comparison.model_validate(response.json()).items
        assert items[0].shap_status == "unavailable" and items[0].shap_statistics is None
        assert items[1].shap_status == "available" and items[1].shap_statistics is not None
    finally:
        owner.execute("""INSERT INTO flood.shap_summaries OVERRIDING SYSTEM VALUE
            SELECT * FROM saved_compare_shap""")
        owner.execute("INSERT INTO flood.shap_contributions SELECT * FROM saved_compare_phi")
        owner.commit()


def test_comparison_metadata_mismatch(http_api, api_data, owner):
    client, _ = http_api
    run = owner.execute(RUN_SQL, ("synthetic_test", "oral", "oral", None, None)).fetchone()
    old = comparison_signature(run)
    meta = copy.deepcopy(run["metadata"])
    meta["shap"]["background_sha256"] = "f" * 64
    with changed(owner, "runs", "metadata", {"run_pk": api_data["other_pk"]}, meta):
        assert client.get("/api/v1/compare?cities=petropavl,oral&" + KIND).status_code == 409
    assert comparison_signature(run) == old


@pytest.mark.parametrize("layer", ["classes", "rf_score", "valid"])
def test_export_bytes_hash(http_api, api_data, layer):
    client, _ = http_api
    response = client.get(f"/api/v1/export/petropavl?{KIND}&layer={layer}")
    assert response.status_code == 200, response.text
    expected = (api_data["bundles"]["maps"] / f"{layer}.tif").read_bytes()
    assert response.content == expected
    assert response.headers["etag"].strip('"') == hashlib.sha256(expected).hexdigest()
    assert response.headers["x-data-kind"] == "synthetic_test"
    assert response.headers["content-type"] == "image/tiff"
    assert str(len(expected)) == response.headers["content-length"]


def test_pdf_handoff(http_api):
    response = http_api[0].get(f"/api/v1/export/petropavl?{KIND}&format=pdf")
    assert response.status_code == 501
    assert response.json()["error"]["code"] == "pdf_export_not_implemented"


def test_cors_and_no_leaked_provenance(http_api, api_data):
    client, _ = http_api
    response = client.get(
        "/api/v1/summary?" + SELECT, headers={"Origin": "https://frontend.example"}
    )
    assert response.headers["access-control-allow-origin"] == "https://frontend.example"
    assert (
        "access-control-allow-origin"
        not in client.get("/api/v1/cities", headers={"Origin": "https://untrusted.example"}).headers
    )
    text = response.text
    for secret in ("file:", str(api_data["bundles"]["maps"]), "source_files", "password", "uri"):
        assert secret not in text
    invalid = client.get(
        "/api/v1/explain?lat=nan&lon=1", headers={"Origin": "https://frontend.example"}
    )
    assert invalid.status_code == 422
    assert invalid.headers["access-control-allow-origin"] == "https://frontend.example"


@pytest.mark.parametrize(
    "uri",
    [
        "http://127.0.0.1:80/secret.tif",
        "https://169.254.169.254/latest/meta-data/",
        "s3://private/secret.tif",
        "file://server/share/secret.tif",
        "file:///etc/passwd",
        "file:///../outside.tif",
        "/vsicurl/https://example.com/secret.tif",
    ],
)
def test_uri_attack_rejected(http_api, api_data, owner, uri):
    identity = {"run_pk": api_data["run_pk"], "bundle": "maps", "filename": "classes.tif"}
    with changed(owner, "assets", "uri", identity, uri):
        for path in (explain_path(api_data["point"]), f"/api/v1/export/petropavl?{KIND}"):
            response = http_api[0].get(path)
            assert response.status_code == 503, response.text
            assert uri not in response.text and "password" not in response.text


def test_missing_shap(http_api, api_data, owner):
    # Preserve summary constraints while making the pixel asset unavailable.
    identity = {"run_pk": api_data["run_pk"], "bundle": "shap", "filename": "base.tif"}
    with changed(owner, "assets", "uri", identity, "file:///missing.tif"):
        response = http_api[0].get(explain_path(api_data["point"]))
        assert response.status_code == 503


def test_result_without_shap(http_api, api_data, owner):
    pk = clone_run(owner, api_data["run_pk"], city="atyrau", run_id="synthetic-no-shap")
    owner.execute("UPDATE flood.runs SET shap_manifest_sha256=NULL WHERE run_pk=%s", (pk,))
    owner.commit()
    try:
        lon, lat = api_data["point"]
        response = http_api[0].get(
            f"/api/v1/explain?city=atyrau&run_id=synthetic-no-shap&lon={lon}&lat={lat}&{KIND}"
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "explanation_unavailable"
    finally:
        owner.execute("DELETE FROM flood.runs WHERE run_pk=%s", (pk,))
        owner.commit()


def test_missing_boundary_version(http_api, api_data):
    path = explain_path(api_data["point"]).replace("synthetic-v1", "missing-version")
    response = http_api[0].get(path)
    assert response.status_code == 200
    assert response.json()["boundary_status"] == "missing_boundaries"
    assert response.json()["boundaries"] == []


@contextmanager
def replaced_raster(owner, api_data, tmp_path, bundle, name, value):
    from rasterio.shutil import copy as cog_copy

    raw = tmp_path / "raw.tif"
    original = api_data["bundles"][bundle] / name
    with rasterio.open(original) as source:
        profile = source.profile
        data = source.read(1)
    data[0, 0] = value
    with rasterio.open(raw, "w", **profile) as target:
        target.write(data, 1)
    replacement = api_data["bundles"]["maps"].parent / f"synthetic-{bundle}-{name}"
    cog_copy(raw, replacement, driver="COG", BLOCKSIZE=128)
    payload = replacement.read_bytes()
    identity = {"run_pk": api_data["run_pk"], "bundle": bundle, "filename": name}
    try:
        with (
            changed(owner, "assets", "uri", identity, replacement.as_uri()),
            changed(owner, "assets", "sha256", identity, hashlib.sha256(payload).hexdigest()),
            changed(owner, "assets", "size_bytes", identity, len(payload)),
        ):
            yield
    finally:
        replacement.unlink()


@pytest.mark.parametrize(
    "bundle,name,value,status,code",
    [
        ("maps", "valid.tif", 0, 404, "nodata"),
        ("shap", "base.tif", 0, 503, "inconsistent_artifact"),
        ("maps", "classes.tif", 5, 503, "inconsistent_artifact"),
    ],
)
def test_pixel_consistency_rejected(
    http_api, api_data, owner, tmp_path, bundle, name, value, status, code
):
    # Modified copies are synthetic attack fixtures, never ingested scientific results.
    with replaced_raster(owner, api_data, tmp_path, bundle, name, value):
        response = http_api[0].get(explain_path(api_data["point"]))
        assert response.status_code == status, response.text
        assert response.json()["error"]["code"] == code


def test_read_only_role_and_transactions(api_data):
    database = Database(api_data["settings"])
    database.open()
    try:
        with database.connection() as conn:
            assert (
                conn.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"]
                == "on"
            )
            with pytest.raises(psycopg.Error):
                conn.execute("DELETE FROM flood.runs")
        with psycopg.connect(api_data["reader_dsn"]) as conn:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("DELETE FROM flood.runs")
    finally:
        database.close()


def test_owner_role_refused(api_data):
    settings = api_data["settings"].model_copy(
        update={"database_url": api_data["settings"].database_url}
    )
    from pydantic import SecretStr

    settings.database_url = SecretStr(api_data["owner_dsn"])
    with serve(create_app(settings)) as url, httpx.Client(base_url=url) as client:
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "unsafe_database_role"
        assert client.get("/health").status_code == 200


def test_http_benchmark(http_api, api_data):
    output = os.environ.get("TG25_BENCHMARK_OUTPUT")
    if output:
        with serve_process(api_data["settings"]) as url, httpx.Client(base_url=url) as client:
            run_benchmark(client, api_data, output)
    else:
        run_benchmark(http_api[0], api_data, None)


def run_benchmark(client, api_data, output):
    ids = ",".join(str(i) for i in api_data["ids"][:2])
    cases = [
        ("health", "/health", 200),
        ("ready", "/ready", 200),
        ("cities_real_empty", "/api/v1/cities", 200),
        ("cities_synthetic", "/api/v1/cities?" + KIND, 200),
        ("summary_analysis_domain", "/api/v1/summary?" + SELECT, 200),
        ("summary_district", f"/api/v1/summary?{SELECT}&boundary_id={api_data['ids'][0]}", 200),
        ("explain_pixel", explain_path(api_data["point"]), 200),
        ("compare_cities", "/api/v1/compare?cities=petropavl,oral&" + KIND, 200),
        (
            "compare_districts",
            f"/api/v1/compare?cities=petropavl,petropavl&boundary_ids={ids}&{KIND}",
            200,
        ),
        ("export_geotiff", "/api/v1/export/petropavl?" + KIND, 200),
        ("export_pdf_unimplemented", f"/api/v1/export/petropavl?{KIND}&format=pdf", 501),
        ("openapi", "/openapi.json", 200),
    ]
    compare_only = os.environ.get("TG25_BENCHMARK_COMPARE_ONLY") == "1"
    if compare_only:
        cases = [case for case in cases if case[0] in {"compare_cities", "compare_districts"}]
    report = benchmark(
        str(client.base_url),
        cases,
        requests=200 if output else 4,
        concurrency=20 if output else 4,
        warmup=20 if output else 1,
    )
    assert all(r["error_rate"] == 0 for r in report["results"])
    if output:
        with psycopg.connect(api_data["owner_dsn"], row_factory=psycopg.rows.dict_row) as conn:
            report["database"] = conn.execute(
                "SELECT version() AS postgres,PostGIS_Full_Version() AS postgis"
            ).fetchone()
        report["fixture"] = {
            "grid_shape": [12, 4],
            "factors": 2,
            "runs": 2,
            "data_kind": "synthetic_test",
            "real_results": 0,
        }
        report["server"] = "separate Uvicorn process, one worker; client process separate"
        if compare_only:
            report["scope"] = "Compare endpoints after review; other endpoints not remeasured"
        report["api_settings"] = {
            "pool_max": api_data["settings"].pool_max,
            "tile_cache_bytes": api_data["settings"].tile_cache_bytes,
            "asset_cache_size": api_data["settings"].asset_cache_size,
        }
        Path(output).write_text(json.dumps(report, indent=2), encoding="utf-8")
        examples = {
            "notice": "SYNTHETIC SOFTWARE FIXTURES ONLY; no real city outputs",
            "cities_real": client.get("/api/v1/cities").json(),
            "summary": client.get("/api/v1/summary?" + SELECT).json(),
            "explain": client.get(explain_path(api_data["point"])).json(),
            "compare": client.get("/api/v1/compare?cities=petropavl,oral&" + KIND).json(),
        }
        Path(output).with_name("http-examples-synthetic.json").write_text(
            json.dumps(examples, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        assert all(r["passes_500ms"] for r in report["results"]), "HTTP p95 acceptance failed"


@pytest.mark.parametrize(
    "corrupt",
    [
        "training",
        "maps",
        "shap",
        "files",
        "output",
        "source",
        "maps_run",
        "source_grid",
        "manifest",
    ],
)
def test_explain_rejects_inconsistent_inputs(http_api, api_data, owner, corrupt):
    client, _ = http_api
    pk = api_data["run_pk"]
    data = owner.execute("SELECT metadata FROM flood.runs WHERE run_pk=%s", (pk,)).fetchone()
    meta = data["metadata"]
    if corrupt == "output":
        meta["shap"]["output_space"] = "unsupported"
    elif corrupt == "maps_run":
        meta["maps"]["run_id"] = "wrong-result"
    elif corrupt == "source_grid":
        meta["maps"]["source_context"]["grid_id"] = "wrong-grid"
    elif corrupt == "manifest":
        meta["maps"]["input_provenance"]["manifest_sha256"] = "0" * 64
    elif corrupt == "files":
        meta["shap"]["factor_files"].reverse()
    elif corrupt == "source":
        meta["shap"]["source_files"].reverse()
    else:
        meta[corrupt]["feature_schema"].reverse()
    with changed(owner, "runs", "metadata", {"run_pk": pk}, meta):
        reply = client.get(explain_path(api_data["point"]))
        assert reply.status_code == 503
        assert reply.json()["error"]["code"] == "inconsistent_artifact"


@pytest.mark.parametrize("field", ["path", "sha256"])
def test_explain_missing_optional_input(http_api, api_data, owner, field):
    client, _ = http_api
    pk = api_data["run_pk"]
    data = owner.execute("SELECT metadata FROM flood.runs WHERE run_pk=%s", (pk,)).fetchone()
    meta = data["metadata"]
    source = meta["shap"]["source_files"][0]
    source[field] = "https://invalid.example/secret.tif" if field == "path" else "0" * 64
    with changed(owner, "runs", "metadata", {"run_pk": pk}, meta):
        reply = client.get(explain_path(api_data["point"]))
        body = Explain.model_validate(reply.json())
        assert body.factors[0].value is None
        assert body.factors[1].value is not None
        assert body.additivity_error <= body.additivity_tolerance
        assert "secret" not in reply.text
