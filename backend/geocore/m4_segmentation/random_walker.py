"""PCA-reduced multichannel Random Walker, with inactive pixels excluded."""

from __future__ import annotations

import numpy as np
from scipy import ndimage
from skimage.segmentation import random_walker

from .seeds import SeedsByClass, _seed_markers
from .similarity import _selected_cube


def random_walker_segment(
    cube: np.ndarray,
    seeds: SeedsByClass,
    *,
    n_components: int = 10,
    beta: float = 130.0,
    min_probability: float = 0.0,
    allowed: np.ndarray | None = None,
    band_mask: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Standardise bands, fit numpy SVD on valid pixels and solve the seeded graph.

    Seedless connected components remain unlabelled with probability zero;
    components containing only one class have probability one for that class.
    """
    if len(seeds) < 2:
        raise ValueError("Random Walker nécessite au moins deux classes de graines")
    if n_components < 1 or not np.isfinite(beta) or beta <= 0:
        raise ValueError("Le nombre de composantes et beta doivent être positifs")
    if not 0 <= min_probability <= 1:
        raise ValueError("La probabilité minimale doit être comprise entre 0 et 1")
    data = _selected_cube(cube, band_mask)
    valid = np.isfinite(data).all(axis=0)
    if allowed is not None:
        if np.shape(allowed) != valid.shape:
            raise ValueError("Le masque autorisé ne correspond pas au cube")
        valid &= np.asarray(allowed, dtype=bool)
    markers, names = _seed_markers(seeds, valid)
    spectra = data[:, valid].T
    scale = spectra.std(axis=0)
    standardised = (spectra - spectra.mean(axis=0)) / np.where(scale > 0, scale, 1)
    _, _, vectors = np.linalg.svd(standardised, full_matrices=False)
    components = min(n_components, *standardised.shape)
    reduced = np.zeros((*valid.shape, components), dtype=float)
    scores = standardised @ vectors[:components].T
    # A common rescaling preserves PCA distances relative to one another while
    # placing beta on skimage's expected image-intensity scale. Unbounded PCA
    # scores otherwise create near-disconnected graphs from standardised noise.
    span = np.ptp(scores)
    reduced[valid] = (scores - scores.min()) / span if span > 0 else scores
    labels = np.zeros(valid.shape, dtype=np.int16)
    probability = np.zeros(valid.shape, dtype=float)
    # Explicit components also avoid singular systems and preserve global codes
    # when skimage internally renumbers the classes present in a component.
    connected, _ = ndimage.label(valid)
    for component, slices in enumerate(ndimage.find_objects(connected), 1):
        if slices is None:
            continue
        mask = connected[slices] == component
        local = np.where(mask, markers[slices], -1)
        codes = np.unique(local[local > 0])
        if not codes.size:
            continue
        if codes.size == 1:
            labels[slices][mask] = codes[0]
            probability[slices][mask] = 1.0
            continue
        if not np.any(local == 0):
            labels[slices][mask] = local[mask]
            probability[slices][mask] = 1.0
            continue
        for code, global_code in enumerate(codes, 1):
            local[mask & (markers[slices] == global_code)] = code
        features = reduced[slices]
        # A constant scene has a uniform graph; a harmless common offset keeps
        # skimage's standard-deviation scaling finite when inactive pixels exist.
        if np.std(features) == 0:
            features = features.copy()
            features[..., 0] = 1.0
            if components == 1:
                features = np.concatenate([features, np.zeros_like(features)], axis=-1)
        probabilities = random_walker(
            features, local, beta=beta, channel_axis=-1,
            mode="bf" if mask.sum() <= 4096 else "cg_j", tol=1e-8, return_full_prob=True,
        )
        maximum = np.clip(probabilities.max(axis=0), 0, 1)
        winner = codes[probabilities.argmax(axis=0)]
        labels[slices][mask & (maximum >= min_probability)] = winner[
            mask & (maximum >= min_probability)
        ]
        probability[slices][mask] = maximum[mask]
    return labels, probability, names
