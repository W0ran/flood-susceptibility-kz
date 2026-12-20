import ast
import io
import tokenize
from pathlib import Path
from unittest.mock import Mock

import pytest
from src.api.boundary_map import BoundaryMapQuery, boundary_map
from src.api.errors import APIError
from src.storage.database import connect

pytestmark = pytest.mark.postgis


@pytest.mark.parametrize("geometry", [None, "x" * 1_000_001])
def test_boundary_geometry_resource_guard(
    monkeypatch: pytest.MonkeyPatch, geometry: str | None
) -> None:
    monkeypatch.setattr("src.api.boundary_map.selected_run", lambda *args: {"run_pk": 1})
    connection = Mock()
    connection.execute.return_value.fetchall.return_value = [{"geometry": geometry}]
    with pytest.raises(APIError) as caught:
        boundary_map(
            connection, BoundaryMapQuery(city="petropavl", boundary_version="synthetic-v1")
        )
    assert caught.value.status == 503 and caught.value.code == "boundary_geometry_limit"


def test_boundary_geometry_contract(web_http: tuple, web_data: dict) -> None:
    params = {
        "city": "petropavl",
        "run_id": "synthetic-web-petropavl",
        "data_kind": "synthetic_test",
        "boundary_version": "synthetic-web-v1",
    }
    response = web_http[1].get("/api/v1/boundaries", params=params)
    assert response.status_code == 200
    value = response.json()
    assert value["type"] == "FeatureCollection" and value["contract_version"] == "tg28-v1"
    assert value["version"]["run_id"] == params["run_id"]
    assert value["version"]["data_kind"] == "synthetic_test"
    assert value["boundary_version"] == "synthetic-web-v1"
    assert value["truncated"] is False and len(value["features"]) == 3
    assert all(feature["geometry"]["type"] == "MultiPolygon" for feature in value["features"])
    assert not any(word in response.text for word in ("source_uri", "file:", "password", "run_pk"))
    with connect(web_data["owner_dsn"]) as conn:
        for feature in value["features"]:
            stored = conn.execute(
                "SELECT geometry_sha256,ST_AsGeoJSON(geom,9)::jsonb AS geometry "
                "FROM flood.boundaries WHERE boundary_id=%s",
                (feature["id"],),
            ).fetchone()
            assert feature["geometry"] == stored["geometry"]
            assert feature["properties"]["geometry_sha256"] == stored["geometry_sha256"]


@pytest.mark.parametrize(
    "changes,status",
    [
        ({"data_kind": "real"}, 404),
        ({"boundary_version": "missing"}, 404),
        ({"boundary_version": "'; DROP SCHEMA flood;--"}, 422),
        ({"url": "file:///private.tif"}, 422),
    ],
)
def test_boundary_geometry_limits(web_http: tuple, changes: dict, status: int) -> None:
    params = {
        "city": "petropavl",
        "run_id": "synthetic-web-petropavl",
        "data_kind": "synthetic_test",
        "boundary_version": "synthetic-web-v1",
        **changes,
    }
    assert web_http[1].get("/api/v1/boundaries", params=params).status_code == status


def test_new_python_files_have_no_comments_or_docstrings() -> None:
    root = Path(__file__).parents[2]
    files = list((root / "tests/web").glob("*.py")) + [root / "src/api/boundary_map.py"]
    for path in files:
        source = path.read_text(encoding="utf-8")
        assert not any(
            token.type == tokenize.COMMENT
            for token in tokenize.generate_tokens(io.StringIO(source).readline)
        ), path
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                assert ast.get_docstring(node) is None, path
