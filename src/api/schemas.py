"""Public contracts deliberately exclude storage URI and arbitrary provenance."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

CityId = Literal["petropavl", "oral", "kulsary", "atyrau"]
DataKind = Literal["real", "synthetic_test"]
Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Selection(Schema):
    city: CityId
    run_id: Identifier | None = None
    data_kind: DataKind = "real"
    boundary_id: int | None = Field(default=None, ge=1, le=2**63 - 1)


class CitiesQuery(Schema):
    data_kind: DataKind = "real"


class ExplainQuery(Schema):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    city: CityId | None = None
    run_id: Identifier | None = None
    data_kind: DataKind = "real"
    boundary_version: Identifier | None = None


class CompareQuery(Schema):
    cities: str = Field(min_length=3, max_length=80, pattern=r"^[a-z,]+$")
    runs: str | None = Field(default=None, max_length=520, pattern=r"^[A-Za-z0-9_.:,-]+$")
    boundary_ids: str | None = Field(default=None, max_length=84, pattern=r"^[0-9,]+$")
    data_kind: DataKind = "real"


class ErrorDetail(Schema):
    code: str
    message: str
    request_id: str


class ErrorResponse(Schema):
    error: ErrorDetail


class Boundary(Schema):
    boundary_id: int
    boundary_kind: str
    admin_code: str
    name: str
    version: str


class Version(Schema):
    city: CityId
    run_id: str
    data_kind: DataKind
    model_id: str
    split_id: str
    grid_id: str
    grid_sha256: str
    classification_id: str
    output_space: str
    bbox: tuple[float, float, float, float]
    boundaries: list[Boundary] = Field(default_factory=list)
    boundaries_truncated: bool = False
    score_semantics: str = "Uncalibrated class-1 RF sampling score; not flood probability"


class City(Schema):
    id: CityId
    name: dict[str, str]
    region: str
    status: Literal["available", "no_results"]
    results: list[Version]
    results_truncated: bool
    shap_run_ids: list[str] = Field(default_factory=list)


class ClassStatistics(Schema):
    class_id: int = Field(ge=1, le=5)
    name: str
    lower_bound: float
    upper_bound: float
    lower_inclusive: bool
    upper_inclusive: bool
    colour: str
    pixel_count: int
    area_m2: float
    share_valid_area: float | None


class Summary(Schema):
    version: Version
    scope: Literal["analysis_domain", "administrative"]
    boundary: Boundary | None
    domain_cells: int
    valid_cells: int
    valid_area_m2: float
    classes: list[ClassStatistics] = Field(min_length=5, max_length=5)
    high_very_high_share: float | None


class Factor(Schema):
    name: str
    shap: float
    value: float | None = None
    value_unit: str | None = None
    importance: float = Field(ge=0)
    share_percent: float = Field(ge=0, le=100)
    unit: Literal["class_1_rf_score"] = "class_1_rf_score"


class Explain(Schema):
    version: Version
    lat: float
    lon: float
    row: int
    column: int
    score: float = Field(ge=0, le=1)
    class_id: int = Field(ge=1, le=5)
    class_name: str
    base_value: float
    factors: list[Factor]
    feature_order: list[str]
    additivity_error: float
    additivity_tolerance: float
    boundary_status: str
    boundaries: list[Boundary]


class ClassShares(Schema):
    very_low: float | None
    low: float | None
    moderate: float | None
    high: float | None
    very_high: float | None


class AggregateShapFactor(Schema):
    feature_id: str
    signed_mean: float | None
    mean_absolute: float | None = Field(ge=0)
    unit: Literal["class_1_rf_score"]


class AggregateShapStatistics(Schema):
    scope: Literal["analysis_domain", "administrative"]
    boundary_id: int | None
    domain_cells: int = Field(ge=0)
    valid_cells: int = Field(ge=0)
    valid_area_m2: float = Field(ge=0)
    mean_base: float | None
    mean_score: float | None = Field(ge=0, le=1)
    features: list[AggregateShapFactor] = Field(min_length=1)


class ComparisonItem(Summary):
    city: CityId
    class_share: ClassShares
    shap_status: Literal["available", "unavailable"]
    shap_statistics: AggregateShapStatistics | None


class Comparison(Schema):
    comparable: Literal[True] = True
    protocol: str = "identical model/split/classification/SHAP background/domain protocol"
    items: list[ComparisonItem]


class ExportQuery(Schema):
    run_id: Identifier | None = None
    data_kind: DataKind = "real"
    format: Literal["geotiff", "pdf"] = "geotiff"
    layer: Literal["rf_score", "classes", "valid"] = "classes"
