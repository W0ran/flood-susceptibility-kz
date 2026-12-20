from pathlib import Path

import pytest
import rasterio
from src.storage.database import connect

pytestmark = pytest.mark.postgis


def test_web_real_catalogue_is_empty(web_http: tuple) -> None:
    response = web_http[1].get("/api/v1/cities")
    assert response.status_code == 200
    assert len(response.json()) == 4
    assert all(city["results"] == [] and city["status"] == "no_results" for city in response.json())


@pytest.mark.parametrize("city", ["petropavl", "oral", "kulsary", "atyrau"])
def test_web_registered_fixture_statistics(web_http: tuple, web_data: dict, city: str) -> None:
    response = web_http[1].get(
        "/api/v1/summary",
        params={
            "city": city,
            "run_id": "synthetic-web-" + city,
            "data_kind": "synthetic_test",
        },
    )
    assert response.status_code == 200
    result = response.json()
    assert result["version"]["data_kind"] == "synthetic_test"
    assert len(result["version"]["boundaries"]) == 6
    directory = Path(web_data["root"]) / ("synthetic-web-" + city)
    with rasterio.open(directory / "classes.tif") as source:
        pixels = source.read(1)
        assert source.overviews(1) == [2, 4, 8]
    assert [int((pixels == value).sum()) for value in range(1, 6)] == [
        row["pixel_count"] for row in result["classes"]
    ]
    with connect(web_data["owner_dsn"]) as conn:
        assets = conn.execute(
            "SELECT uri FROM flood.assets WHERE uri LIKE %s", (directory.as_uri() + "%",)
        ).fetchall()
        assert len(assets) == 3
