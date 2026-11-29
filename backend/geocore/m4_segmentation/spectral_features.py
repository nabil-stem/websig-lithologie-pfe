"""Diagnostic absorption features used by the M4 "validation des creux d'absorption SWIR".

Rationale and sources: docs/decisions/ADR-001-swir-absorption-features.md.
Key point: carbonate-fluorapatite (francolite) has **no strong diagnostic VNIR-SWIR band**
(its P-O bands are in the thermal IR). Phosphate is therefore validated by (1) similarity of
band depths to the user's seeds and (2) contrast against the well-known features of the
minerals it is mixed with in the Ouled Abdoun series: carbonates (dolomite/calcite), clays
(Al-OH), chert/opal (Si-OH) and iron oxides.

Wavelengths are in nanometres. Values are defaults — every one is overridable from the API.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

Confidence = Literal["high", "medium", "low"]


@dataclass(frozen=True)
class AbsorptionFeature:
    key: str
    label_fr: str
    center_nm: float
    left_shoulder_nm: float
    right_shoulder_nm: float
    minerals: tuple[str, ...]
    confidence: Confidence
    note: str = ""


FEATURES: dict[str, AbsorptionFeature] = {
    f.key: f
    for f in (
        AbsorptionFeature(
            "fe3_900", "Fe³⁺ (oxydes de fer)", 900, 760, 1270,
            ("hématite", "goethite"), "high",
            "Large bande de champ cristallin 860–920 nm.",
        ),
        AbsorptionFeature(
            "cfa_2150", "Inflexion carbonate-fluorapatite", 2150, 2110, 2180,
            ("carbonate-fluorapatite (francolite)",), "low",
            "Faible, signalée sur les stériles de Benguerir (2025) ; recouvre le doublet "
            "kaolinite 2165 nm. Indice de soutien, jamais un critère seul.",
        ),
        AbsorptionFeature(
            "aloh_2205", "Al-OH (argiles)", 2205, 2120, 2250,
            ("kaolinite", "smectite", "illite"), "high",
            "Kaolinite : doublet 2165/2205 nm ; illite : 2200 + 2350 nm.",
        ),
        AbsorptionFeature(
            "sioh_2250", "Si-OH (opale, silex)", 2250, 2180, 2290,
            ("opale", "calcédoine"), "medium",
            "Bande large ; niveaux de silex fréquents dans la série phosphatée.",
        ),
        AbsorptionFeature(
            "co3_2330", "CO₃ (carbonates)", 2330, 2250, 2400,
            ("dolomite ~2320 nm", "calcite ~2340 nm"), "high",
            "Position du minimum : dolomite 2315–2325, calcite 2335–2345 nm. "
            "Le phosphate est comparativement plat entre 2230 et 2400 nm.",
        ),
    )
}

# Bands that are unusable from orbit (atmospheric water vapour) — EMIT flags them bad too.
ATMOSPHERIC_GAPS_NM: tuple[tuple[float, float], ...] = ((1340.0, 1450.0), (1790.0, 1960.0))


def _interp_at(wavelengths: np.ndarray, spectra: np.ndarray, target_nm: float) -> np.ndarray:
    """Linear interpolation of spectra (..., B) at one wavelength, ignoring NaN bands."""
    idx = np.searchsorted(wavelengths, target_nm)
    idx = int(np.clip(idx, 1, len(wavelengths) - 1))
    w0, w1 = wavelengths[idx - 1], wavelengths[idx]
    t = 0.0 if w1 == w0 else (target_nm - w0) / (w1 - w0)
    return spectra[..., idx - 1] * (1 - t) + spectra[..., idx] * t


def band_depth(
    wavelengths_nm: np.ndarray,
    spectra: np.ndarray,
    feature: AbsorptionFeature,
    search_half_width_nm: float = 20.0,
) -> np.ndarray:
    """Continuum-removed band depth, 1 − R_min / R_continuum, for spectra shaped (..., B).

    The continuum is the straight line between the two shoulders; R_min is the minimum of the
    continuum-removed spectrum within ±`search_half_width_nm` of the feature centre (so a
    shifted minimum — dolomite vs calcite — is still captured). Positive = absorption.
    Returns NaN where the shoulders or the window contain no finite data.
    """
    wl = np.asarray(wavelengths_nm, dtype="float64")
    spec = np.asarray(spectra, dtype="float64")
    if wl.ndim != 1 or spec.shape[-1] != wl.size:
        raise ValueError("spectra last axis must match wavelengths")
    order = np.argsort(wl)
    wl, spec = wl[order], spec[..., order]

    r_left = _interp_at(wl, spec, feature.left_shoulder_nm)
    r_right = _interp_at(wl, spec, feature.right_shoulder_nm)
    in_window = np.abs(wl - feature.center_nm) <= search_half_width_nm
    if not in_window.any():
        raise ValueError(f"no band within ±{search_half_width_nm} nm of {feature.center_nm} nm")
    wl_win = wl[in_window]
    span = feature.right_shoulder_nm - feature.left_shoulder_nm
    frac = (wl_win - feature.left_shoulder_nm) / span
    continuum = r_left[..., None] * (1 - frac) + r_right[..., None] * frac
    with np.errstate(invalid="ignore", divide="ignore"):
        removed = spec[..., in_window] / continuum
        depth = 1.0 - np.nanmin(np.where(np.isfinite(removed), removed, np.nan), axis=-1)
    return depth
