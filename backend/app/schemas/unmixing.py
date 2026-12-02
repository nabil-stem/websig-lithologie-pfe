"""Module 5 contract: hyperspectral-only cube ("HSI direct") and spectral unmixing requests."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class HsiDirectParams(BaseModel):
    hsi_bin: int = Field(2, ge=1, le=4, description="Moyenne de n bandes voisines (2 → 125 bandes)")
    resolution_m: float | None = Field(
        None, ge=20, le=120, description="Pas de la grille UTM (défaut : résolution native ≈ 60 m)")


class HsiDirectRequest(BaseModel):
    hsi_scene_id: str = Field(..., description="Scène hyperspectrale (EMIT) préparée")
    params: HsiDirectParams = HsiDirectParams()


class UnmixingParams(BaseModel):
    n_endmembers: int | None = Field(
        None, ge=2, le=20, description="Nombre de matériaux ; vide = estimé par HySime (plafonné)")
    max_endmembers: int = Field(8, ge=2, le=20, description="Plafond de l'estimation HySime")
    spectral_range: Literal["full", "swir"] = Field(
        "full", description="full : 420–2450 nm ; swir : 2000–2450 nm (argiles, carbonates)")
    max_pixels: int = Field(6_000_000, ge=10_000, le=20_000_000,
                            description="Au-delà, calcul sur un aperçu du COG (×2, ×4…)")
    seed: int = Field(0, ge=0, le=2**31 - 1)
    mineral_context: Literal["all", "sedimentary"] = Field(
        "all", description="sedimentary : candidats limités aux minéraux des bassins "
        "sédimentaires (carbonates, argiles, évaporites, apatites, oxydes de fer)")


class UnmixingRequest(BaseModel):
    cube_job_id: str = Field(..., description="Tâche de recalage/fusion ou hyperspectral direct")
    params: UnmixingParams = UnmixingParams()
