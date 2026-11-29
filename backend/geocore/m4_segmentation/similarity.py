"""Spectral distances on reflectance windows (bands, rows, columns)."""

from __future__ import annotations

import numpy as np

from .seeds import SeedsByClass


def _selected_cube(cube: np.ndarray, band_mask: np.ndarray | None = None) -> np.ndarray:
    data = np.asarray(cube, dtype=np.float64)
    if data.ndim != 3:
        raise ValueError("Le cube doit avoir la forme (bandes, lignes, colonnes)")
    if band_mask is not None:
        mask = np.asarray(band_mask, dtype=bool)
        if mask.shape != (data.shape[0],):
            raise ValueError("Le masque de bandes ne correspond pas au cube")
        data = data[mask]
    if not data.shape[0]:
        raise ValueError("Au moins une bande valide est nécessaire")
    return data


def _paired(cube, ref, band_mask):
    data = _selected_cube(cube, band_mask)
    reference = np.asarray(ref, dtype=np.float64)
    if reference.shape != (np.shape(cube)[0],):
        raise ValueError("Le spectre de référence ne correspond pas au cube")
    if band_mask is not None:
        reference = reference[np.asarray(band_mask, dtype=bool)]
    valid = np.isfinite(data).all(axis=0) & np.isfinite(reference).all()
    return data, reference[:, None, None], valid


def spectral_angle(
    cube: np.ndarray, ref: np.ndarray, band_mask: np.ndarray | None = None
) -> np.ndarray:
    """Return SAM in radians; zero norms or nonfinite selected bands give NaN.

    Ported from Phosphate_Detection_/src/segmentation.py::distance_angle_spectral,
    with explicit band exclusion and strict nodata handling.
    """
    data, reference, valid = _paired(cube, ref, band_mask)
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
        pixel_norm = np.linalg.norm(data, axis=0)
        ref_norm = np.linalg.norm(reference, axis=0)
        unit_pixel = data / pixel_norm
        unit_ref = reference / ref_norm
        # Half-angle formula avoids arccos cancellation near identical spectra.
        angle = 2 * np.arctan2(np.linalg.norm(unit_pixel - unit_ref, axis=0),
                               np.linalg.norm(unit_pixel + unit_ref, axis=0))
    valid &= (pixel_norm > 0) & (ref_norm > 0) & np.isfinite(angle)
    return np.where(valid, angle, np.nan)


def weighted_distance(
    cube: np.ndarray,
    ref: np.ndarray,
    weights: np.ndarray | None = None,
    band_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Return sqrt(sum(weights * (pixel - ref)**2) / sum(weights))."""
    data, reference, valid = _paired(cube, ref, band_mask)
    weight = np.ones(np.shape(cube)[0]) if weights is None else np.asarray(weights, dtype=float)
    if weight.shape != (np.shape(cube)[0],):
        raise ValueError("Les poids ne correspondent pas au cube")
    if band_mask is not None:
        weight = weight[np.asarray(band_mask, dtype=bool)]
    if not np.isfinite(weight).all() or np.any(weight < 0) or weight.sum() <= 0:
        raise ValueError("Les poids doivent être finis, positifs ou nuls, et de somme positive")
    with np.errstate(invalid="ignore", over="ignore"):
        distance = np.sqrt(np.sum(weight[:, None, None] * (data - reference) ** 2, axis=0)
                           / weight.sum())
    return np.where(valid & np.isfinite(distance), distance, np.nan)


def class_references(
    cube: np.ndarray, seeds: SeedsByClass, band_mask: np.ndarray | None = None
) -> dict[str, np.ndarray]:
    """Return fixed nanmean seed spectra, retaining the original band indexing."""
    _selected_cube(cube, band_mask)
    data = np.asarray(cube, dtype=float)
    references = {}
    for name in sorted(seeds):
        positions = seeds[name]
        if not positions:
            raise ValueError(f"Aucune graine pour la classe {name}")
        for row, col in positions:
            if not (0 <= row < data.shape[1] and 0 <= col < data.shape[2]):
                raise ValueError(f"Graine hors de l'emprise pour la classe {name}")
        spectra = np.stack([data[:, row, col] for row, col in positions])
        finite = np.isfinite(spectra)
        count = finite.sum(axis=0)
        mean = np.full(data.shape[0], np.nan)
        np.divide(np.where(finite, spectra, 0).sum(axis=0), count, out=mean, where=count > 0)
        if band_mask is not None:
            mean[~np.asarray(band_mask, dtype=bool)] = np.nan
        references[name] = mean
    return references
