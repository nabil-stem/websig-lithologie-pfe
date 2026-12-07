from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class CoregistrationParams(BaseModel):
    """Paramètres du recalage (valeurs par défaut validées sur Khouribga, CONTEXT §4.1)."""

    band: Literal["B04", "B08"] = Field("B08", description="Bande Sentinel-2 de référence")
    resolution_m: float = Field(60.0, ge=20, le=120, description="Pas de la grille commune")
    fc: float = Field(0.15, ge=0.05, le=0.45, description="Coupure du passe-bas (cycles/pixel)")
    window_px: int = Field(128, ge=32, le=512, description="Taille des fenêtres (px de la grille)")
    stride_px: int | None = Field(None, ge=8, le=512, description="Pas (défaut : moitié)")
    upsample: int = Field(100, ge=10, le=200)
    min_valid: float = Field(0.95, ge=0.5, le=1.0)
    r_min: float = Field(0.5, ge=0.0, le=1.0)
    mad_k: float = Field(3.0, gt=0, le=10)
    min_affine_gain: float = Field(0.20, ge=0, le=1)
    max_cloud_probability: float = Field(0.5, ge=0, le=1)
    export_cog: bool = Field(True, description="Produire le tenseur fusionné COG à 10 m")
    sharpening: Literal["hybrid", "bilinear", "mhfu"] = Field(
        "hybrid",
        description="Passage de l'EMIT à 10 m : « hybrid » injecte le détail spatial de "
                    "Sentinel-2 sans modifier les profondeurs de bande SWIR ; « bilinear » "
                    "interpole seul ; « mhfu » utilise le modèle MHFU-former préentraîné.")
    hsi_bin: int = Field(
        2, ge=1, le=3,
        description="Moyennage spectral des bandes EMIT voisines (2 : pas ≈ 15 nm, cube et durée "
                    "de fusion divisés par deux, rapport signal/bruit × √2 ; 1 : bandes natives).")


class CoregistrationRequest(BaseModel):
    hsi_scene_id: str = Field(..., description="Scène hyperspectrale (EMIT / PRISMA / EnMAP)")
    msi_scene_id: str = Field(..., description="Scène Sentinel-2 de référence")
    params: CoregistrationParams = CoregistrationParams()
