import ast
import io
import tokenize
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from src.api.config import Settings
from src.api.main import create_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(Settings())) as client:
        yield client


@pytest.mark.parametrize(
    "path,status",
    [
        ("/api/v1/tiles/petropavl/layers", 503),
        ("/api/v1/tiles/petropavl/legend?data_kind=synthetic_test", 403),
        ("/api/v1/tiles/astana/tilejson.json", 422),
        ("/api/v1/tiles/oral/tilejson.json?layer=ahp", 422),
        ("/api/v1/tiles/oral/tilejson.json?url=https://localhost/file.tif", 422),
        ("/tiles/oral/-1/0/0.png", 422),
        ("/tiles/oral/25/0/0.png", 422),
        ("/tiles/oral/0/1/0.png", 422),
        ("/tiles/oral/2/0/4.png", 422),
        ("/tiles/oral/2/-1/0.png", 422),
        ("/tiles/oral/2/0/0.png?tile_size=4096", 422),
        ("/tiles/oral/2/0/0.png?resampling=bilinear", 422),
        ("/tiles/oral/2/0/0.png?run_id=../../x", 422),
        ("/tiles/oral/2/0/0.png?data_kind=synthetic_test", 403),
    ],
)
def test_safe_http_errors(client: TestClient, path: str, status: int) -> None:
    response = client.get(path)
    assert response.status_code == status, response.text
    assert set(response.json()) == {"error"}
    assert "localhost" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_openapi_tile_contract(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    for path in (
        "/tiles/{city}/{z}/{x}/{y}.png",
        "/api/v1/tiles/{city}/tilejson.json",
        "/api/v1/tiles/{city}/legend",
        "/api/v1/tiles/{city}/layers",
    ):
        assert path in schema["paths"]
    assert (
        "image/png"
        in schema["paths"]["/tiles/{city}/{z}/{x}/{y}.png"]["get"]["responses"]["200"]["content"]
    )
    tilejson = schema["components"]["schemas"]["TileJSON"]["properties"]
    assert "result_version" in tilejson and tilejson["tilejson"]["default"] == "3.0.0"
    assert "uri" not in tilejson and "run_pk" not in tilejson


@pytest.mark.parametrize(
    "options",
    [
        {"xyz_min_zoom": 10, "xyz_max_zoom": 5},
        {"xyz_max_zoom": 25},
        {"xyz_tile_sizes": [1024]},
        {"xyz_tile_sizes": [256, 256]},
        {"xyz_cache_bytes": -1},
        {"xyz_render_workers": 100},
        {"xyz_public_base_url": "https://name:password@example.com"},
        {"xyz_public_base_url": "file:///tmp"},
    ],
)
def test_configuration_bounds(options: dict) -> None:
    with pytest.raises(ValueError):
        Settings(**options)


def test_new_files_have_no_comments_or_docstrings() -> None:
    root = Path(__file__).parents[2]
    files = list((root / "src/api/tiles").glob("*.py")) + list((root / "tests/tiles").glob("*.py"))
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not any(
            t.type == tokenize.COMMENT for t in tokenize.generate_tokens(io.StringIO(text).readline)
        ), path.name
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                assert ast.get_docstring(node) is None, (path.name, getattr(node, "name", "module"))
