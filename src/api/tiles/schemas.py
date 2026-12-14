from typing import Literal

from pydantic import Field
from titiler.core.models.mapbox import TileJSON as BaseTileJSON

from ..schemas import DataKind, Identifier, Schema, Version

LayerId = Literal["classes", "rf_score"]
TileSize = Literal[128, 256, 512]


class ResultQuery(Schema):
    run_id: Identifier | None = None
    data_kind: DataKind = "real"


class TileQuery(ResultQuery):
    layer: LayerId = "classes"
    tile_size: int = Field(default=256, ge=128, le=512)


class LegendEntry(Schema):
    class_id: int = Field(ge=1, le=5)
    name: str
    lower_bound: float = Field(ge=0, le=1)
    upper_bound: float = Field(ge=0, le=1)
    lower_inclusive: bool
    upper_inclusive: bool
    colour: str


class Legend(Schema):
    contract_version: Literal["tg26-v1"] = "tg26-v1"
    version: Version
    classes: list[LegendEntry] = Field(min_length=5, max_length=5)
    score_semantics: str = "Uncalibrated class-1 RF sampling score; not future flood probability"


class Layer(Schema):
    id: LayerId
    unit: Literal["susceptibility_class", "class_1_rf_score"]
    resampling: Literal["nearest", "bilinear"]
    overview_policy: str
    tilejson: str
    legend: str


class Layers(Schema):
    contract_version: Literal["tg26-v1"] = "tg26-v1"
    version: Version
    minzoom: int
    maxzoom: int
    tile_sizes: list[int]
    layers: list[Layer]


class TileJSON(BaseTileJSON):
    contract_version: Literal["tg26-v1"] = "tg26-v1"
    result_version: Version
    layer: LayerId
    tile_size: TileSize
    crs: Literal["EPSG:3857"] = "EPSG:3857"
    legend: str
    unit: str
    resampling: Literal["nearest", "bilinear"]
    overview_policy: str
