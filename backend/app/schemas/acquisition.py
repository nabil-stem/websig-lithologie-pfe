"""PFE 1 (Modules 1–2) contract: catalogue search, recommended pairs, acquisition request."""

from __future__ import annotations

import math
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from geocore.acquisition.pairs import MAX_S2_DATES
from geocore.io.clip import validate_roi

MAX_SIDE_KM = 80.0          # keeps a single acquisition within one EMIT swath and a few S2 tiles
MAX_ITEMS_PER_DATE = 8      # Sentinel-2 items of one date over an 80 km box (tiles × datastrips)


class SearchRequest(BaseModel):
    bbox: tuple[float, float, float, float] = Field(..., description="[O, S, E, N] en degrés")
    date_from: date
    date_to: date
    max_cloud: float = Field(20, ge=0, le=100)
    sensors: list[Literal["EMIT", "SENTINEL2"]] = Field(
        default_factory=lambda: ["EMIT", "SENTINEL2"])
    # EMIT-first selection (see geocore.acquisition.pairs): EMIT eligibility, then the
    # Sentinel-2 window gathered around it for the cloud-free composite.
    min_emit_coverage: float = Field(80, ge=0, le=100)
    s2_window_days: float = Field(5, gt=0, le=15)
    s2_max_window_days: float = Field(10, gt=0, le=30)

    @field_validator("bbox")
    @classmethod
    def _bbox(cls, v):
        w, s, e, n = v
        if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
            raise ValueError("Emprise invalide : il faut ouest < est et sud < nord (degrés)")
        return v

    @model_validator(mode="after")
    def _dates(self) -> SearchRequest:
        if self.date_to < self.date_from:
            raise ValueError("La date de fin précède la date de début")
        if (self.date_to - self.date_from).days > 3 * 366:
            raise ValueError("Période limitée à 3 ans par recherche")
        if self.s2_max_window_days < self.s2_window_days:
            raise ValueError("La fenêtre Sentinel-2 élargie doit être au moins égale à la "
                             "fenêtre initiale")
        return self


def check_acquisition_bbox(v):
    w, s, e, n = v
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ValueError("Emprise invalide")
    lat = abs((s + n) / 2)
    width_km = (e - w) * 111.32 * math.cos(math.radians(lat))
    height_km = (n - s) * 110.57
    if max(width_km, height_km) > MAX_SIDE_KM:
        raise ValueError(f"Emprise trop grande ({width_km:.0f} × {height_km:.0f} km) : "
                         f"{MAX_SIDE_KM:.0f} km de côté au maximum")
    return v


class AcquireRequest(BaseModel):
    label: str = Field(..., pattern=r"^[a-z0-9][a-z0-9\-]{1,40}$",
                       description="Identifiant court, ex. benguerir-center")
    bbox: tuple[float, float, float, float] | None = Field(
        None, description="[O, S, E, N] WGS 84 ; déduit du polygone `roi` s'il est donné")
    roi: dict | None = Field(None, description=(
        "Polygone GeoJSON (WGS 84) dessiné sur la carte : découpage strict, pixels hors polygone "
        "mis à nodata"))
    emit_id: str | None = Field(None, pattern=r"^EMIT_[A-Za-z0-9_]+$")
    # Up to MAX_S2_DATES dates × MAX_ITEMS_PER_DATE items (several MGRS tiles, each possibly split
    # in complementary _0/_1 datastrips); several dates → cloud-free composite.
    s2_ids: list[str] = Field(default_factory=list, max_length=MAX_S2_DATES * MAX_ITEMS_PER_DATE)
    s2_composite: Literal["median", "mean"] = "median"

    @field_validator("bbox")
    @classmethod
    def _bbox(cls, v):
        return None if v is None else check_acquisition_bbox(v)

    @model_validator(mode="after")
    def _something(self) -> AcquireRequest:
        if self.roi is not None:
            self.bbox = check_acquisition_bbox(validate_roi(self.roi))
        if self.bbox is None:
            raise ValueError("Emprise manquante : donnez `bbox` ou le polygone `roi`")
        if not self.emit_id and not self.s2_ids:
            raise ValueError("Choisissez au moins une scène EMIT ou Sentinel-2")
        return self
