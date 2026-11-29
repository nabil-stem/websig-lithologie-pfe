"""Configurable NDVI and seed-relative absorption gates (ADR-001)."""

from __future__ import annotations

import warnings

import numpy as np

from .seeds import SeedsByClass
from .similarity import _selected_cube
from .spectral_features import ATMOSPHERIC_GAPS_NM, FEATURES, band_depth


def ndvi(red: np.ndarray, nir: np.ndarray) -> np.ndarray:
    red, nir = np.broadcast_arrays(np.asarray(red, dtype=float), np.asarray(nir, dtype=float))
    denominator = red + nir
    result = np.full(red.shape, np.nan)
    valid = np.isfinite(red) & np.isfinite(nir) & (denominator != 0)
    np.divide(nir - red, denominator, out=result, where=valid)
    return result


def ndvi_exclusion(red, nir, threshold: float = 0.30) -> np.ndarray:
    """True for finite NDVI <= threshold (default awaits supervisor confirmation)."""
    values = ndvi(red, nir)
    return np.isfinite(values) & (values <= threshold)


def band_depth_stack(cube, wavelengths_nm, keys: list[str]) -> dict[str, np.ndarray]:
    """Compute available features; omit uncovered windows rather than extrapolate.

    Globally invalid bands and atmospheric gaps are excluded. Both shoulders
    must be bracketed by usable wavelengths and a centre band must lie within
    +/-20 nm, as in spectral_features.band_depth. Supply HSI bands only: this
    wavelength-only interface carries no source/FWHM metadata with which to
    distinguish broad MSI bands inside an otherwise covered HSI window.
    """
    data = _selected_cube(cube)
    wavelengths = np.asarray(wavelengths_nm, dtype=float)
    if wavelengths.shape != (data.shape[0],):
        raise ValueError("Les longueurs d'onde ne correspondent pas au cube")
    usable = np.isfinite(wavelengths) & np.isfinite(data).any(axis=(1, 2))
    for low, high in ATMOSPHERIC_GAPS_NM:
        usable &= ~((wavelengths >= low) & (wavelengths <= high))
    order = np.argsort(wavelengths[usable])
    wl = wavelengths[usable][order]
    spectra = np.moveaxis(data[usable][order], 0, -1)
    result = {}
    for key in keys:
        feature = FEATURES[key]
        if wl.size < 2 or not np.any(np.abs(wl - feature.center_nm) <= 20):
            continue
        if feature.left_shoulder_nm < wl[0] or feature.right_shoulder_nm > wl[-1]:
            continue
        # The existing pure band_depth helper emits this warning for all-nodata
        # pixels. Preserve their NaNs without exposing a routine warning.
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", "All-NaN slice encountered", RuntimeWarning)
            result[key] = band_depth(wl, spectra, feature)
    return result


def validate_absorption(
    labels,
    class_names,
    cube,
    wavelengths_nm,
    seeds: SeedsByClass,
    *,
    keys=("aloh_2205", "co3_2330", "fe3_900"),
    k_mad: float = 3.0,
    mad_floor: float = 0.005,
) -> tuple[np.ndarray, dict]:
    """Require every available depth to match median +/- k * robust seed spread.

    Stats use the original class population for each key, independently. `mad`
    is the raw median absolute deviation; the gate uses max(1.4826*mad, floor).
    A covered key without finite seed depths removes that class conservatively
    and reports null median/mad. Defaults require supervisor calibration.
    """
    if not np.isfinite(k_mad) or not np.isfinite(mad_floor) or k_mad < 0 or mad_floor < 0:
        raise ValueError("Les paramètres MAD doivent être finis et positifs ou nuls")
    original = np.asarray(labels)
    if original.shape != np.shape(cube)[1:]:
        raise ValueError("Les labels ne correspondent pas au cube")
    result = original.copy()
    depths = band_depth_stack(cube, wavelengths_nm, list(keys))
    stats = {"skipped_keys": [key for key in keys if key not in depths]}
    for code, name in enumerate(class_names, 1):
        population = original == code
        keep = population.copy()
        stats[name] = {}
        positions = seeds.get(name, [])
        for key, depth in depths.items():
            samples = np.array([depth[row, col] for row, col in positions
                                if 0 <= row < depth.shape[0] and 0 <= col < depth.shape[1]])
            samples = samples[np.isfinite(samples)]
            median = float(np.median(samples)) if samples.size else None
            mad = float(np.median(np.abs(samples - median))) if samples.size else None
            compatible = np.zeros(population.shape, dtype=bool)
            if samples.size:
                compatible = (np.isfinite(depth)
                              & (np.abs(depth - median) <= k_mad * max(mad * 1.4826, mad_floor)))
            kept = int(np.count_nonzero(population & compatible))
            stats[name][key] = {"median": median, "mad": mad, "kept": kept,
                                "removed": int(population.sum()) - kept}
            keep &= compatible
        result[population & ~keep] = 0
    return result, stats


def phosphate_preset(
    cube, wavelengths_nm, *, t_co3: float = 0.08, t_aloh: float = 0.05
) -> np.ndarray:
    """Optional phosphate-compatible gate; weak CFA evidence is never required.

    ADR-001 thresholds are placeholders to calibrate with the supervisor.
    Missing carbonate or Al-OH coverage cannot validate a pixel.
    """
    depths = band_depth_stack(cube, wavelengths_nm, ["co3_2330", "aloh_2205"])
    allowed = np.ones(np.shape(cube)[1:], dtype=bool)
    for key, threshold in (("co3_2330", t_co3), ("aloh_2205", t_aloh)):
        if key not in depths:
            return np.zeros_like(allowed)
        allowed &= np.isfinite(depths[key]) & (depths[key] < threshold)
    return allowed
