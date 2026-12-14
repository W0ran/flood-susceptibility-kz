"""Environment configuration. Secrets never enter public schemas."""

from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .schemas import DataKind, Identifier


class ComparisonProtocol(BaseModel):
    id: Identifier
    data_kind: DataKind
    approval_reference: str = Field(min_length=1, max_length=256)
    bundle_sha256: list[str] = Field(min_length=2, max_length=100)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FLOOD_API_", extra="ignore", hide_input_in_errors=True
    )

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
    xyz_min_zoom: int = Field(default=0, ge=0, le=24)
    xyz_max_zoom: int = Field(default=18, ge=0, le=24)
    xyz_tile_sizes: list[int] = Field(default_factory=lambda: [256, 512])
    xyz_cache_bytes: int = Field(default=64_000_000, ge=0, le=256_000_000)
    xyz_cache_entries: int = Field(default=512, ge=0, le=4096)
    xyz_render_workers: int = Field(default=4, ge=1, le=16)
    xyz_public_base_url: str = ""

    @model_validator(mode="after")
    def validate_xyz(self) -> "Settings":
        if self.xyz_min_zoom > self.xyz_max_zoom:
            raise ValueError("xyz_min_zoom must not exceed xyz_max_zoom")
        if (
            256 not in self.xyz_tile_sizes
            or len(set(self.xyz_tile_sizes)) != len(self.xyz_tile_sizes)
            or not set(self.xyz_tile_sizes) <= {128, 256, 512}
        ):
            raise ValueError("Tile sizes must be a unique subset of 128/256/512 including 256")
        if self.xyz_public_base_url:
            parsed = urlsplit(self.xyz_public_base_url)
            if (
                parsed.scheme not in {"https", "http"}
                or not parsed.netloc
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("Use a credential-free HTTP(S) public base URL")
        return self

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
