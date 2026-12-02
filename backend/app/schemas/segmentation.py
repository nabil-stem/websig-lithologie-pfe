"""Module 4 contract: seeds, semi-automatic segmentation request and report.

Defaults are chosen for field geologists (Ouled Abdoun): angles in degrees, areas in hectares,
"phosphate-compatible" wording. Every default is saved in the job's params for traceability.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

# The 4 lithological categories of the Benguerir / Ouled Abdoun literature (phosphate-rich,
# carbonate-rich, clay-dominated, siliceous — ADR-003 B1) + one optional non-lithological class.
LITHOLOGY_PRESETS: list[dict[str, str]] = [
    {"name": "Phosphate", "color": "#e8b03a",
     "hint": "Faciès riche en phosphate (couches exploitables) — creux CO₃ et Al-OH faibles"},
    {"name": "Calcaire / dolomie", "color": "#6fa8dc",
     "hint": "Faciès carbonaté (bancs intercalaires) — creux CO₃ marqué vers 2320–2340 nm"},
    {"name": "Marne / argile", "color": "#93c47d",
     "hint": "Faciès argileux / marneux — creux Al-OH vers 2205 nm"},
    {"name": "Silex", "color": "#c27ba0",
     "hint": "Faciès siliceux (chert, silex) — Si-OH large vers 2250 nm"},
    {"name": "Stériles / verses", "color": "#999999",
     "hint": "Classe d'occupation (remblais mélangés), non lithologique — optionnelle"},
]


class SeedIn(BaseModel):
    lon: float = Field(..., ge=-180, le=180)
    lat: float = Field(..., ge=-90, le=90)
    class_name: str = Field(..., min_length=1, max_length=60)
    source: Literal["click", "csv"] = "click"
    id: str | None = Field(None, max_length=80)


class SeedCsvResult(BaseModel):
    seeds: list[SeedIn]
    errors: list[dict]
    crs: str
    rows_read: int


class SegmentationParams(BaseModel):
    method: Literal["region_growing", "random_walker", "svm"] = "region_growing"
    metric: Literal["sam", "weighted"] = "sam"
    # 3° calibrated on the real Khouribga cube (ADR-002): 5° labelled 66 % of the window, 2° 37 %.
    sam_threshold_deg: float = Field(3.0, gt=0, le=30, description="Seuil d'angle spectral (°)")
    weighted_threshold: float = Field(0.05, gt=0, le=1, description="Seuil RMS (réflectance)")
    sam_auto_coverage: float | None = Field(
        None, gt=0.05, lt=0.95,
        description="Seuil SAM automatique : fraction visée de la zone proche d'une classe")
    connectivity: Literal[4, 8] = 8
    spectral_range: Literal["full", "swir"] = Field(
        "full", description="full = VNIR+SWIR HSI ; swir = 2000–2450 nm (minéralogie)")
    # Random Walker
    rw_components: int = Field(10, ge=2, le=40)
    rw_beta: float = Field(130.0, gt=0, le=10_000)
    rw_min_probability: float = Field(0.0, ge=0, le=1)
    # SVM (supervised, trained on the seeds; best classifier of the lab C4 study)
    svm_radius_px: int = Field(
        1, ge=0, le=3, description="Voisinage des graines pris comme exemples")
    svm_min_probability: float = Field(
        0.5, ge=0, le=1, description="En dessous, le pixel reste non classé")
    # Geological constraints (ADR-001)
    ndvi_exclusion: bool = True
    ndvi_max: float = Field(0.30, ge=-1, le=1)
    absorption_validation: bool = True
    absorption_keys: list[Literal["fe3_900", "aloh_2205", "sioh_2250", "co3_2330", "cfa_2150"]] = \
        Field(default_factory=lambda: ["aloh_2205", "co3_2330", "fe3_900"])
    absorption_k_mad: float = Field(3.0, gt=0, le=20)
    absorption_mad_floor: float = Field(
        0.01, ge=0, le=0.2, description="Plancher MAD : tolérance ±3×0,01 en profondeur de bande")
    phosphate_preset: bool = Field(
        False, description="Règle experte CO₃/Al-OH faibles (classe Phosphate)")
    # Cleaning and vectorisation
    opening_radius_px: int = Field(1, ge=0, le=5)
    closing_radius_px: int = Field(1, ge=0, le=5)
    # ADR-003: ≈ 3 native EMIT pixels (0.36 ha each); smaller polygons are resampling artefacts.
    min_area_ha: float = Field(1.0, ge=0, le=1000, description="Unité minimale de cartographie")
    simplify_m: float = Field(10.0, ge=0, le=200)
    # Processing extent
    margin_m: float = Field(1500.0, ge=100, le=20_000, description="Marge autour des graines")
    max_pixels: int = Field(400_000, ge=10_000, le=4_000_000, description="Budget pixels (RAM)")


class SegmentationRequest(BaseModel):
    cube_job_id: str = Field(..., pattern=r"^[0-9a-f]{32}$", description="Tâche de recalage (COG)")
    seeds: list[SeedIn] = Field(..., min_length=1, max_length=5000)
    params: SegmentationParams = SegmentationParams()

    @model_validator(mode="after")
    def _check(self) -> SegmentationRequest:
        classes = {s.class_name for s in self.seeds}
        if self.params.method in ("random_walker", "svm") and len(classes) < 2:
            name = "Random Walker" if self.params.method == "random_walker" else "Le SVM"
            raise ValueError(f"{name} nécessite au moins deux classes de graines")
        return self


class ReportRequest(BaseModel):
    """Rapport géologique d'une segmentation : texte libre du géologue + métadonnées."""

    title: str = Field("Cartographie lithologique semi-automatique", min_length=3, max_length=160)
    author: str = Field("", max_length=120)
    organisation: str = Field("", max_length=160)
    notes: str = Field("", max_length=20_000, description=(
        "Interprétation (texte brut ; ligne vide = paragraphe, « - » = liste, « # » = titre)"))
