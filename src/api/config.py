"""Environment configuration. Secrets never enter public schemas."""

from pathlib import Path

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .schemas import DataKind, Identifier


class ComparisonProtocol(BaseModel):
    id: Identifier
    data_kind: DataKind
    approval_reference: str = Field(min_length=1, max_length=256)
    bundle_sha256: list[str] = Field(min_length=2, max_length=100)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FLOOD_API_", extra="ignore")

    database_url: SecretStr = SecretStr("")
    raster_roots: list[Path] = Field(default_factory=list)
    cors_origins: list[str] = Field(default_factory=list)
    allow_synthetic: bool = False
    comparison_protocols: list[ComparisonProtocol] = Field(default_factory=list)
    pool_min: int = Field(default=1, ge=1, le=16)
    pool_max: int = Field(default=8, ge=1, le=32)
    pool_timeout: float = Field(default=2, gt=0, le=10)
    statement_timeout_ms: int = Field(default=2000, ge=100, le=10000)
    asset_cache_size: int = Field(default=256, ge=0, le=1024)
    tile_cache_bytes: int = Field(default=32_000_000, ge=0, le=128_000_000)
    max_asset_bytes: int = Field(default=20_000_000_000, ge=1024)

    @model_validator(mode="after")
    def validate_options(self):
        if self.pool_min > self.pool_max:
            raise ValueError("pool_min must not exceed pool_max")
        if any(o == "*" or not o.startswith(("http://", "https://")) for o in self.cors_origins):
            raise ValueError("Use explicit HTTP(S) CORS origins")
        self.raster_roots = [p.resolve(strict=True) for p in self.raster_roots]
        if any(not p.is_dir() for p in self.raster_roots):
            raise ValueError("Raster roots must be existing directories")
        return self
