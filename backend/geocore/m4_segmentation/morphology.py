"""Per-class smoothing with original class ownership protected."""

from __future__ import annotations

import numpy as np
from scipy import ndimage
from skimage.morphology import disk


def smooth_labels(
    labels,
    *,
    opening_radius: int = 1,
    closing_radius: int = 1,
    min_area_px: int = 20,
    fill_holes: bool = True,
) -> np.ndarray:
    """Open, close, fill holes and remove small components using 8-connectivity.

    An original class pixel may be retained or cleared, never relabelled as
    another class. New overlaps on background use the lowest class code.
    """
    original = np.asarray(labels)
    if original.ndim != 2 or not np.issubdtype(original.dtype, np.integer):
        raise ValueError("Une carte entière de labels 2D est requise")
    if min(opening_radius, closing_radius, min_area_px) < 0 or np.any(original < 0):
        raise ValueError("Les labels, rayons et surfaces doivent être positifs ou nuls")
    result = np.zeros_like(original)
    for code in np.unique(original[original > 0]):
        mask = original == code
        if opening_radius:
            mask = ndimage.binary_opening(mask, structure=disk(opening_radius))
        if closing_radius:
            # Padding preserves classes touching the window boundary.
            padded = np.pad(mask, closing_radius)
            padded = ndimage.binary_closing(padded, structure=disk(closing_radius))
            mask = padded[closing_radius:-closing_radius, closing_radius:-closing_radius]
        if fill_holes:
            mask = ndimage.binary_fill_holes(mask)
        mask &= ((original == 0) | (original == code)) & (result == 0)
        components, _ = ndimage.label(mask, structure=np.ones((3, 3)))
        sizes = np.bincount(components.ravel())
        keep = sizes >= min_area_px
        keep[0] = False
        result[keep[components]] = code
    return result
