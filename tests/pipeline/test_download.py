import json
import sys
import types

import numpy as np
import pytest
import rasterio
import requests
from rasterio.transform import from_origin

from pipeline.download import SOURCES, climate, fetcher, osm, run, soilgrids, worldcover
from pipeline.download.http import download_file
from pipeline.download.raster import mosaic_to_bbox


# ---------- http ----------
class FakeResponse:
    def __init__(self, status=200, chunks=(b"abc", b"def")):
        self.status_code = status
        self._chunks = chunks

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)

    def iter_content(self, chunk_size):
        yield from self._chunks


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def get(self, url, stream, timeout):
        self.calls += 1
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_download_writes_file(tmp_path):
    path = download_file("http://x", tmp_path / "a.bin", http=FakeSession([FakeResponse()]))
    assert path.read_bytes() == b"abcdef"
    assert not list(tmp_path.glob("*.part"))


def test_download_skips_existing(tmp_path):
    target = tmp_path / "a.bin"
    target.write_bytes(b"old")
    session = FakeSession([])
    download_file("http://x", target, http=session)
    assert session.calls == 0 and target.read_bytes() == b"old"


def test_download_retries_connection_errors(tmp_path):
    session = FakeSession([requests.ConnectionError("x"), FakeResponse()])
    download_file("http://x", tmp_path / "a.bin", http=session, pause_s=0)
    assert session.calls == 2


def test_download_retries_server_errors(tmp_path):
    session = FakeSession([FakeResponse(503), FakeResponse()])
    download_file("http://x", tmp_path / "a.bin", http=session, pause_s=0)
    assert session.calls == 2


def test_download_does_not_retry_404(tmp_path):
    session = FakeSession([FakeResponse(404), FakeResponse()])
    with pytest.raises(requests.HTTPError):
        download_file("http://x", tmp_path / "a.bin", http=session, pause_s=0)
    assert session.calls == 1
    assert not (tmp_path / "a.bin").exists()


# ---------- worldcover ----------
@pytest.mark.parametrize(
    "bbox, tiles",
    [
        ((68.70, 54.57, 69.65, 55.17), ["N54E066", "N54E069"]),  # Petropavl
        ((50.92, 50.95, 51.82, 51.56), ["N48E048", "N48E051", "N51E048", "N51E051"]),  # Oral
        ((53.69, 46.74, 54.35, 47.17), ["N45E051", "N45E054"]),  # Kulsary
    ],
)
def test_worldcover_tiles(bbox, tiles):
    assert worldcover.tile_names(bbox) == tiles


def test_worldcover_url():
    assert worldcover.tile_url("N54E069").endswith(
        "/v200/2021/map/ESA_WorldCover_10m_2021_v200_N54E069_Map.tif"
    )


def _tile(path, west, north, value, size=30, res=0.1, dtype="uint8", nodata=0):
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=size,
        height=size,
        count=1,
        dtype=dtype,
        crs="EPSG:4326",
        transform=from_origin(west, north, res, res),
        nodata=nodata,
    ) as dst:
        dst.write(np.full((size, size), value, dtype=dtype), 1)
    return path


def test_worldcover_fetch_reads_only_the_bbox(tmp_path):
    _tile(tmp_path / "N54E066.tif", 66, 57, 30)
    _tile(tmp_path / "N54E069.tif", 69, 57, 50)
    out = worldcover.fetch(
        (68.7, 54.6, 69.6, 55.2),
        tmp_path / "city",
        tmp_path,
        url_for=lambda name: str(tmp_path / f"{name}.tif"),
    )
    with rasterio.open(out) as src:
        assert src.bounds.left == pytest.approx(68.7, abs=0.1)
        assert set(np.unique(src.read(1))) == {30, 50}


def test_mosaic_crops_to_bbox(tmp_path):
    a = _tile(tmp_path / "a.tif", 66, 57, 10)
    b = _tile(tmp_path / "b.tif", 69, 57, 50)
    out = mosaic_to_bbox([a, b], (68.5, 54.5, 69.5, 55.5), tmp_path / "out.tif", nodata=0)
    with rasterio.open(out) as src:
        data = src.read(1)
        assert src.bounds.left == pytest.approx(68.5) and src.bounds.top == pytest.approx(55.5)
        assert set(np.unique(data)) == {10, 50}


# ---------- osm ----------
OVERPASS = {
    "elements": [
        {
            "type": "way",
            "id": 1,
            "tags": {"waterway": "river", "name": "Есиль"},
            "geometry": [{"lat": 54.8, "lon": 69.0}, {"lat": 54.9, "lon": 69.1}],
        },
        {
            "type": "way",
            "id": 2,
            "tags": {"natural": "water"},
            "geometry": [
                {"lat": 54.8, "lon": 69.0},
                {"lat": 54.8, "lon": 69.01},
                {"lat": 54.81, "lon": 69.01},
                {"lat": 54.8, "lon": 69.0},
            ],
        },
        {
            "type": "way",
            "id": 3,
            "tags": {"building": "yes"},
            "geometry": [
                {"lat": 54.85, "lon": 69.1},
                {"lat": 54.85, "lon": 69.1001},
                {"lat": 54.8501, "lon": 69.1001},
                {"lat": 54.85, "lon": 69.1},
            ],
        },
        {
            "type": "way",
            "id": 4,
            "tags": {"highway": "primary"},
            "geometry": [{"lat": 54.8, "lon": 69.0}, {"lat": 54.9, "lon": 69.1}],
        },
        {
            "type": "relation",
            "id": 5,
            "tags": {"natural": "water", "type": "multipolygon"},
            "members": [
                {
                    "type": "way",
                    "role": "outer",
                    "geometry": [
                        {"lat": 54.0, "lon": 69.0},
                        {"lat": 54.0, "lon": 69.1},
                        {"lat": 54.1, "lon": 69.1},
                        {"lat": 54.1, "lon": 69.0},
                        {"lat": 54.0, "lon": 69.0},
                    ],
                },
                {
                    "type": "way",
                    "role": "inner",
                    "geometry": [
                        {"lat": 54.04, "lon": 69.04},
                        {"lat": 54.04, "lon": 69.06},
                        {"lat": 54.06, "lon": 69.06},
                        {"lat": 54.06, "lon": 69.04},
                        {"lat": 54.04, "lon": 69.04},
                    ],
                },
            ],
        },
    ]
}


def test_overpass_query_uses_s_w_n_e():
    query = osm.build_query((69.0, 54.5, 69.5, 55.0))
    assert "(54.5,69.0,55.0,69.5)" in query
    assert "out tags geom" in query


def test_osm_layers():
    layers = osm.to_layers(OVERPASS)
    assert list(layers["rivers"].osm_id) == [1]
    assert sorted(layers["water"].osm_id) == [2, 5]
    assert list(layers["buildings"].osm_id) == [3]
    lake = layers["water"].set_index("osm_id").geometry[5]
    assert lake.area == pytest.approx(0.01 - 0.0004, rel=1e-6)  # hole is cut out


def test_osm_empty_answer_gives_empty_layers():
    layers = osm.to_layers({"elements": []})
    assert all(len(f) == 0 for f in layers.values())


def test_osm_fetch_uses_cache(tmp_path):
    bbox = (69.0, 54.0, 69.2, 55.0)
    cache = tmp_path / "tiles" / "osm_{:.3f}_{:.3f}_{:.3f}_{:.3f}.json".format(*bbox)
    cache.parent.mkdir()
    cache.write_text(json.dumps(OVERPASS))
    out = osm.fetch(bbox, tmp_path / "city", tmp_path / "tiles")
    import geopandas as gpd

    assert len(gpd.read_file(out, layer="rivers")) == 1
    assert len(gpd.read_file(out, layer="buildings")) == 1


@pytest.mark.parametrize(
    "answer",
    [
        {"elements": [], "remark": 'runtime error: Query timed out in "query" at line 3'},
        {"elements": [], "remark": "runtime error: Query run out of memory using about 2048 MB"},
        {"remark": "no elements key"},
        ["not", "a", "mapping"],
    ],
)
def test_overpass_incomplete_answer_is_rejected(answer):
    # review of PR #17, F4
    with pytest.raises(osm.OverpassError):
        osm.check_answer(answer)


def test_overpass_empty_answer_is_accepted():
    assert osm.check_answer({"elements": []}) == {"elements": []}


class _FakeOverpass:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    def post(self, url, data, timeout):
        self.calls += 1
        answer = self.answers.pop(0)

        class R:
            def raise_for_status(self):
                pass

            def json(self):
                return answer

        return R()


def test_overpass_error_on_first_mirror_tries_the_next(tmp_path):
    http = _FakeOverpass([{"elements": [], "remark": "runtime error: timeout"}, OVERPASS])
    out = osm.fetch((69.0, 54.0, 69.2, 54.2), tmp_path / "city", tmp_path / "tiles", http=http)
    import geopandas as gpd

    assert http.calls == 2
    assert len(gpd.read_file(out, layer="rivers")) == 1


def test_overpass_error_everywhere_writes_nothing(tmp_path):
    bad = {"elements": [], "remark": "runtime error: timeout"}
    http = _FakeOverpass([bad, bad])
    with pytest.raises(RuntimeError, match="Overpass"):
        osm.fetch((69.0, 54.0, 69.2, 54.2), tmp_path / "city", tmp_path / "tiles", http=http)
    assert not (tmp_path / "city" / "osm.gpkg").exists()
    assert not list((tmp_path / "tiles").glob("*.json")) if (tmp_path / "tiles").exists() else True


def test_incomplete_cache_is_queried_again(tmp_path):
    bbox = (69.0, 54.0, 69.2, 54.2)
    cache = tmp_path / "tiles" / "osm_{:.3f}_{:.3f}_{:.3f}_{:.3f}.json".format(*bbox)
    cache.parent.mkdir()
    cache.write_text(json.dumps({"elements": [], "remark": "runtime error: timeout"}))
    http = _FakeOverpass([OVERPASS])
    osm.fetch(bbox, tmp_path / "city", tmp_path / "tiles", http=http)
    assert http.calls == 1


def _ring(x0, y0, x1, y1):
    return [
        {"lat": y0, "lon": x0},
        {"lat": y0, "lon": x1},
        {"lat": y1, "lon": x1},
        {"lat": y1, "lon": x0},
        {"lat": y0, "lon": x0},
    ]


def test_building_multipolygon_relation_with_hole():
    # review of PR #17, F5: a courtyard building mapped as a relation
    data = {
        "elements": [
            {
                "type": "relation",
                "id": 70,
                "tags": {"type": "multipolygon", "building": "apartments"},
                "members": [
                    {
                        "type": "way",
                        "ref": 71,
                        "role": "outer",
                        "geometry": _ring(69.0, 54.0, 69.1, 54.1),
                    },
                    {
                        "type": "way",
                        "ref": 72,
                        "role": "inner",
                        "geometry": _ring(69.04, 54.04, 69.06, 54.06),
                    },
                ],
            },
            # the outer way is also tagged building: it must not be counted twice
            {
                "type": "way",
                "id": 71,
                "tags": {"building": "yes"},
                "geometry": _ring(69.0, 54.0, 69.1, 54.1),
            },
            {
                "type": "way",
                "id": 80,
                "tags": {"building": "house"},
                "geometry": _ring(69.2, 54.2, 69.21, 54.21),
            },
        ]
    }
    buildings = osm.to_layers(data)["buildings"].set_index("osm_id")
    assert sorted(buildings.index) == [70, 80]
    assert buildings.geometry[70].area == pytest.approx(0.01 - 0.0004, rel=1e-6)
    assert buildings.building[70] == "apartments"


def test_query_asks_for_building_relations():
    assert 'relation["building"]["type"="multipolygon"]' in osm.build_query((69, 54, 70, 55))


@pytest.fixture(autouse=True)
def _no_overpass_pause(monkeypatch):
    monkeypatch.setattr(osm, "PAUSE_S", 0)


def test_overpass_html_error_page_is_rejected(tmp_path):
    class Html:
        def raise_for_status(self):
            pass

        def json(self):
            raise ValueError("Expecting value")

    class Http:
        calls = 0

        def post(self, url, data, timeout):
            Http.calls += 1
            return Html()

    with pytest.raises(RuntimeError, match="not JSON"):
        osm.query_overpass("q", http=Http(), rounds=2)
    assert Http.calls == 2 * len(osm.OVERPASS_URLS)


def test_bbox_is_split_into_tiles():
    tiles = osm.split_bbox((68.7, 54.57, 69.65, 55.17), max_deg=0.25)
    assert len(tiles) == 4 * 3
    assert tiles[0][:2] == (68.7, 54.57) and tiles[-1][2:] == pytest.approx((69.65, 55.17))


def test_tile_answers_are_merged_without_duplicates():
    a = {"elements": [{"type": "way", "id": 1}, {"type": "way", "id": 2}]}
    b = {"elements": [{"type": "way", "id": 2}, {"type": "relation", "id": 2}]}
    merged = osm.merge_answers([a, b])
    assert [(e["type"], e["id"]) for e in merged["elements"]] == [
        ("way", 1),
        ("way", 2),
        ("relation", 2),
    ]


# ---------- soilgrids ----------
def test_soil_layer_names():
    assert soilgrids.layer_name("clay", "0-5cm") == "soil_clay_0_5cm"


def test_soil_reads_and_warps_any_crs(tmp_path):
    # a projected source raster (like Homolosine) is warped to the WGS 84 bbox
    src = tmp_path / "clay_mercator.tif"
    with rasterio.open(
        src,
        "w",
        driver="GTiff",
        width=200,
        height=200,
        count=1,
        dtype="int16",
        crs="EPSG:3857",
        transform=from_origin(7_640_000, 7_380_000, 500, 500),
        nodata=-32768,
    ) as dst:
        dst.write(np.full((200, 200), 250, dtype="int16"), 1)
    template = str(tmp_path / "{prop}_{depth}.tif")
    for prop in soilgrids.PROPERTIES:
        for depth in soilgrids.DEPTHS:
            (tmp_path / f"{prop}_{depth}.tif").write_bytes(src.read_bytes())
    bbox = (69.0, 54.5, 69.5, 54.8)
    paths = soilgrids.fetch(bbox, tmp_path / "out", tmp_path, source_template=template)
    assert len(paths) == 9
    with rasterio.open(paths[0]) as out:
        assert out.crs.to_epsg() == 4326
        assert out.bounds.left == pytest.approx(69.0) and out.bounds.top == pytest.approx(54.8)
        data = out.read(1)
        assert (data[data != soilgrids.NODATA] == 250).all()


# ---------- climate ----------
def _monthly(var, value_fn):
    import pandas as pd
    import xarray as xr

    time = pd.date_range("1990-01-01", "2024-12-01", freq="MS")
    lat = np.array([55.0, 54.9583, 54.9167])  # descending, like TerraClimate
    lon = np.array([69.0, 69.0417, 69.0833])
    values = np.stack([np.full((3, 3), value_fn(t), dtype="float32") for t in time])
    return xr.DataArray(
        values, coords={"time": time, "lat": lat, "lon": lon}, dims=("time", "lat", "lon"), name=var
    )


def test_climate_summary_and_files(tmp_path):
    def opener(var, bbox):
        if var == "ppt":
            return _monthly("ppt", lambda t: 25.0)  # 300 mm / year
        return _monthly(
            "swe",
            lambda t: (
                80.0 if (t.month == 3 and t.year == 2024) else (40.0 if t.month == 3 else 0.0)
            ),
        )

    paths = climate.fetch((69.0, 54.9, 69.1, 55.0), tmp_path, tmp_path, opener=opener)
    values = {}
    for p in paths:
        with rasterio.open(p) as src:
            values[p.stem] = src.read(1)
            assert src.crs.to_epsg() == 4326
            assert src.transform.e < 0  # north up
    assert np.allclose(values["climate_ppt_annual"], 300)
    assert np.allclose(values["climate_swe_march"], 40)
    assert np.allclose(values["climate_swe_march_2024"], 80)


def test_climate_incomplete_normal_is_rejected():
    ppt = _monthly("ppt", lambda t: 25.0)
    swe = _monthly("swe", lambda t: 0.0)
    gap = ppt.where(ppt["time"].dt.year != 2005, drop=True)  # a missing year
    with pytest.raises(RuntimeError, match="expected 360"):
        climate.summarise(gap, swe)


def test_climate_uses_the_official_1950_aggregation():
    assert len(climate.OPENDAP_URLS) == 1
    assert "1950_CurrentYear" in climate.OPENDAP_URLS[0]
    assert climate.OPENDAP_URLS[0].startswith("https://thredds.northwestknowledge.net/")


# ---------- registry and dem ----------
def test_sources():
    assert set(SOURCES) == {"dem", "worldcover", "osm", "soilgrids", "climate"}


def test_unknown_source():
    with pytest.raises(SystemExit, match="Unknown source"):
        fetcher("landsat")


def test_dem_adapter_uses_tg18_downloader(tmp_path, monkeypatch):
    def fake_download_dem(city, bbox, output_dir):
        output_dir.mkdir(parents=True, exist_ok=True)
        return _tile(output_dir / f"{city}_dem.tif", 69, 55, 120, size=10, dtype="int16")

    module = types.ModuleType("pipeline.download_dem")
    module.download_dem = fake_download_dem
    monkeypatch.setitem(sys.modules, "pipeline.download_dem", module)
    from pipeline.download import dem

    out = dem.fetch((69, 54, 70, 55), tmp_path / "city", tmp_path / "tiles")
    with rasterio.open(out) as src:
        assert out.name == "dem.tif" and src.read(1)[0, 0] == 120


def test_run_reports_failures_and_continues(settings, tmp_path, monkeypatch, capsys):
    calls = []

    def ok(bbox, out_dir, tiles_dir, force=False):
        calls.append("ok")
        return out_dir

    def broken(bbox, out_dir, tiles_dir, force=False):
        raise ConnectionError("offline")

    monkeypatch.setattr("pipeline.download.fetcher", lambda s: broken if s == "osm" else ok)
    with pytest.raises(SystemExit, match="osm"):
        run(settings, "petropavl", sources=["osm", "worldcover"], root=tmp_path)
    assert calls == ["ok"]
    assert "osm FAILED" in capsys.readouterr().out
