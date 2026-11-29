"""Simultaneous, fixed-reference spectral region growing."""

from __future__ import annotations

import heapq
from typing import Literal

import numpy as np

from .seeds import SeedsByClass, _seed_markers
from .similarity import _selected_cube, class_references, spectral_angle, weighted_distance


def grow_regions(
    cube: np.ndarray,
    seeds: SeedsByClass,
    *,
    threshold: float = 0.08,
    metric: Literal["sam", "weighted"] = "sam",
    connectivity: Literal[4, 8] = 8,
    allowed: np.ndarray | None = None,
    band_mask: np.ndarray | None = None,
    max_pixels_per_class: int | None = None,
) -> tuple[np.ndarray, list[str]]:
    """Grow only connected pixels below threshold; equal costs use sorted names.

    Valid seeds are fixed anchors, counted in the per-class limit. References
    never drift as the frontier grows. Other classes' anchors are never claimed.
    """
    if metric not in ("sam", "weighted") or connectivity not in (4, 8):
        raise ValueError("Métrique ou connectivité invalide")
    if not np.isfinite(threshold) or threshold < 0:
        raise ValueError("Le seuil doit être fini et positif ou nul")
    if max_pixels_per_class is not None and max_pixels_per_class < 1:
        raise ValueError("La limite de pixels doit être positive")
    data = _selected_cube(cube, band_mask)
    valid = np.isfinite(data).all(axis=0)
    if allowed is not None:
        if np.shape(allowed) != valid.shape:
            raise ValueError("Le masque autorisé ne correspond pas au cube")
        valid &= np.asarray(allowed, dtype=bool)
    labels, names = _seed_markers(seeds, valid)
    clean_seeds = {name: list(zip(*np.nonzero(labels == code), strict=True))
                   for code, name in enumerate(names, 1)}
    references = class_references(cube, clean_seeds, band_mask)
    distance_fn = spectral_angle if metric == "sam" else weighted_distance
    distances = [distance_fn(cube, references[name], band_mask=band_mask) for name in names]
    counts = [int(np.sum(labels == code)) for code in range(1, len(names) + 1)]
    if max_pixels_per_class is not None and any(n > max_pixels_per_class for n in counts):
        raise ValueError("La limite de pixels est inférieure au nombre de graines")
    offsets = [(dr, dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1)
               if (dr or dc) and (connectivity == 8 or abs(dr) + abs(dc) == 1)]
    queued = np.zeros((len(names), *labels.shape), dtype=bool)
    queue = []

    def enqueue(row: int, col: int, code: int) -> None:
        for dr, dc in offsets:
            r, c = row + dr, col + dc
            if not (0 <= r < labels.shape[0] and 0 <= c < labels.shape[1]):
                continue
            if labels[r, c] or not valid[r, c] or queued[code - 1, r, c]:
                continue
            queued[code - 1, r, c] = True
            distance = distances[code - 1][r, c]
            if np.isfinite(distance) and distance <= threshold:
                heapq.heappush(queue, (float(distance), code, r, c))

    for row, col in zip(*np.nonzero(labels), strict=True):
        enqueue(row, col, int(labels[row, col]))
    while queue:
        _, code, row, col = heapq.heappop(queue)
        if labels[row, col]:
            continue
        if max_pixels_per_class is not None and counts[code - 1] >= max_pixels_per_class:
            continue
        labels[row, col] = code
        counts[code - 1] += 1
        enqueue(row, col, code)
    return labels, names
