"""HTTP contracts without PostGIS; failures are safe and deterministic."""

import logging
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from src.api.config import Settings
from src.api.database import SafePoolLog
from src.api.errors import APIError
from src.api.main import create_app


class Unavailable:
    def open(self):
        pass

    def close(self):
        pass

    def ready(self):
        raise APIError(503, "database_unavailable", "Database is unavailable")

    @contextmanager
    def connection(self):
        raise APIError(503, "database_unavailable", "Database is unavailable")
        yield


@pytest.fixture
def client():
    with TestClient(create_app(Settings(), Unavailable())) as client:
        yield client


@pytest.mark.parametrize(
    "path,status",
    [
        ("/health", 200),
        ("/ready", 503),
        ("/docs", 200),
        ("/redoc", 200),
        ("/openapi.json", 200),
        ("/api/v1/cities", 503),
        ("/missing", 404),
        ("/api/v1/cities?data_kind=synthetic_test", 403),
        ("/api/v1/cities?uri=http://localhost", 422),
        ("/api/v1/summary?city=astana", 422),
        ("/api/v1/summary?city=petropavl&run_id=x%27%3BDELETE", 422),
        ("/api/v1/summary?city=oral&boundary_id=-1", 422),
        ("/api/v1/summary?city=oral&boundary_id=99999999999999999999", 422),
        ("/api/v1/summary?city=oral&uri=http://localhost", 422),
        ("/api/v1/explain?lat=nan&lon=1", 422),
        ("/api/v1/explain?lat=inf&lon=1", 422),
        ("/api/v1/explain?lat=91&lon=0", 422),
        ("/api/v1/explain?lat=0&lon=-181", 422),
        ("/api/v1/explain?lat=true&lon=0", 422),
        ("/api/v1/explain?lat=1&lon=2&url=file:///etc/passwd", 422),
        ("/api/v1/export/oral?format=exe", 422),
        ("/api/v1/export/oral?layer=../../password", 422),
        ("/api/v1/compare?cities=oral%27,atyrau", 422),
    ],
)
def test_http_status(client, path, status):
    response = client.get(path)
    assert response.status_code == status, response.text
    assert len(response.headers["x-request-id"]) == 32
    if status >= 400:
        body = response.json()
        assert set(body) == {"error"}
        assert set(body["error"]) == {"code", "message", "request_id"}
        assert body["error"]["request_id"] == response.headers["x-request-id"]
        assert not any(s in response.text for s in ("DELETE", "passwd", "localhost", "Traceback"))


def test_openapi_contract(client):
    spec = client.get("/openapi.json").json()
    for route in ("cities", "summary", "explain", "compare", "export/{city}"):
        method = spec["paths"]["/api/v1/" + route]["get"]
        assert {"200", "403", "404", "409", "422", "500", "501", "503"} <= method[
            "responses"
        ].keys()
    assert (
        "image/tiff" in spec["paths"]["/api/v1/export/{city}"]["get"]["responses"]["200"]["content"]
    )
    assert "uri" not in spec["components"]["schemas"]["Version"]["properties"]
    schemas = spec["components"]["schemas"]
    assert schemas["Comparison"]["properties"]["items"]["items"]["$ref"].endswith("/ComparisonItem")
    assert {"city", "class_share", "shap_status", "shap_statistics"} <= schemas["ComparisonItem"][
        "properties"
    ].keys()
    assert {"very_low", "low", "moderate", "high", "very_high"} == schemas["ClassShares"][
        "properties"
    ].keys()
    assert {"feature_id", "signed_mean", "mean_absolute", "unit"} == schemas["AggregateShapFactor"][
        "properties"
    ].keys()
    assert "provenance" not in schemas["AggregateShapStatistics"]["properties"]


def test_method_error(client):
    assert client.post("/api/v1/cities").status_code == 405
    assert client.post("/api/v1/cities").json()["error"]["code"] == "http_error"


def test_credentials_log_redaction():
    record = logging.LogRecord("psycopg.pool", 40, "", 0, "failure %s", ("SECRET-DSN",), None)
    assert SafePoolLog().filter(record)
    assert "SECRET" not in record.getMessage()


def test_safe_unexpected_failure():
    class Broken(Unavailable):
        def ready(self):
            raise RuntimeError("password=PRIVATE /secret/path")

    with TestClient(create_app(Settings(), Broken())) as client:
        response = client.get("/ready")
        assert response.status_code == 500
        assert "PRIVATE" not in response.text and "/secret" not in response.text


@pytest.mark.parametrize(
    "options",
    [
        {"pool_min": 10, "pool_max": 2},
        {"cors_origins": ["*"]},
        {"pool_max": 1000},
        {"statement_timeout_ms": 1},
    ],
)
def test_configuration_limits(options):
    with pytest.raises(ValueError):
        Settings(**options)
