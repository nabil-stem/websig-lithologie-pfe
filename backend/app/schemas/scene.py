"""PFE 1 ↔ PFE 2 hand-off contract (docs/CONTEXT.md §6).

PFE 1 writes `data/interim/<scene_id>/manifest.json`; PFE 2 reads it through this model.
Change it only with the agreement of both PFE students.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class BandInfo(BaseModel):
    index: int = Field(ge=1, description="1-based band index in the raster")
    name: str
    wavelength_nm: float = Field(gt=0)
    fwhm_nm: float | None = Field(default=None, gt=0)
    good: bool = True


class SceneProduct(BaseModel):
    scene_id: str = Field(pattern=r"^[A-Za-z0-9_.\-]+$")
    sensor: Literal["EMIT", "PRISMA", "ENMAP", "SENTINEL2"]
    kind: Literal["hsi", "msi"]
    acquired_at: datetime
    roi_geojson: dict[str, Any]
    crs: str = Field(examples=["EPSG:4326", "EPSG:32629"])
    raster_path: str = Field(description="Relative to the data directory")
    reflectance_scale: float = Field(default=1.0, gt=0)
    nodata: float | None = -9999
    bands: list[BandInfo] = Field(min_length=1)
    quality_mask_path: str | None = None
    checksum_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _check_bands(self) -> SceneProduct:
        indexes = [b.index for b in self.bands]
        if len(set(indexes)) != len(indexes):
            raise ValueError("band indexes must be unique")
        if self.kind == "hsi" and self.sensor == "SENTINEL2":
            raise ValueError("Sentinel-2 is a multispectral (msi) sensor")
        return self

    @property
    def good_bands(self) -> list[BandInfo]:
        return [b for b in self.bands if b.good]
