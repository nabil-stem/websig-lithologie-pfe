"""Cross-validation splitters for pixel classification of a labelled image (C4).

Two outer protocols over the labelled pixels of one scene:

* :func:`random_stratified_folds` — the usual stratified K-fold on pixels. Neighbouring pixels are
  strongly correlated (same field, same outcrop, point-spread function of the sensor), so a test
  pixel almost always has a near-duplicate neighbour in the training set: the score is optimistic.
* :func:`spatial_block_folds` — the image is tiled into square blocks, and whole blocks are
  assigned to folds (greedy, roughly balanced per class). Optionally a buffer removes the training
  pixels lying within ``buffer`` pixels of a test block, so that training and test pixels are never
  adjacent. This estimates the accuracy on *new areas*, which is what a map is used for.

Plus a "few samples" regime, :func:`cap_per_class`, that keeps at most ``n`` training pixels per
class (drawn at random from the training folds) to mimic 10–100 field points per lithology.

All indices returned are positions in the arrays given by :func:`labelled_pixels` (row-major order
of the labelled pixels), not flat image indices. Every function is deterministic for a given seed.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage
from sklearn.model_selection import StratifiedKFold


@dataclass(frozen=True)
class Fold:
    """One outer split: indices into the labelled-pixel arrays."""

    train: np.ndarray
    test: np.ndarray


@dataclass(frozen=True)
class LabelledPixels:
    """Coordinates and class of every labelled pixel (row-major order)."""

    rows: np.ndarray
    cols: np.ndarray
    y: np.ndarray
    shape: tuple[int, int]


def labelled_pixels(labels: np.ndarray, classes: list[int] | None = None) -> LabelledPixels:
    """Labelled pixels of a ground-truth map (0 = unlabelled), optionally restricted to ``classes``."""
    keep = labels > 0
    if classes is not None:
        keep &= np.isin(labels, classes)
    rows, cols = np.nonzero(keep)
    return LabelledPixels(rows, cols, labels[rows, cols].astype(int), labels.shape)


# --------------------------------------------------------------------------- random protocol
def random_stratified_folds(y: np.ndarray, n_folds: int = 5, seed: int = 0) -> list[Fold]:
    """Stratified K-fold on individual pixels (the optimistic, commonly published protocol)."""
    skf = StratifiedKFold(n_splits=n_folds, shuffle=True, random_state=seed)
    return [Fold(np.sort(tr), np.sort(te)) for tr, te in skf.split(np.zeros(len(y)), y)]


# --------------------------------------------------------------------------- spatial protocol
def block_ids(rows: np.ndarray, cols: np.ndarray, shape: tuple[int, int], block_size: int) -> np.ndarray:
    """Id of the square ``block_size`` × ``block_size`` tile containing each pixel (row-major tiles)."""
    if block_size < 1:
        raise ValueError("block_size must be >= 1")
    n_block_cols = -(-shape[1] // block_size)
    return (rows // block_size) * n_block_cols + (cols // block_size)


def assign_blocks_to_folds(blocks: np.ndarray, y: np.ndarray, n_folds: int, seed: int = 0) -> dict[int, int]:
    """Greedy assignment of blocks to folds, balancing every class across folds.

    Blocks are visited from the largest to the smallest (ties broken by a seeded shuffle); each goes
    to the fold whose sum of squared per-class fractions grows least, i.e. the fold currently
    poorest in the classes this block contains. A class that lives in a single block will still be
    in a single fold — that is a property of the data, reported by :func:`fold_diagnostics`.
    """
    rng = np.random.default_rng(seed)
    uniq_blocks, block_of = np.unique(blocks, return_inverse=True)
    classes, class_of = np.unique(y, return_inverse=True)
    counts = np.zeros((len(uniq_blocks), len(classes)))
    np.add.at(counts, (block_of, class_of), 1)
    weight = 1.0 / counts.sum(axis=0) ** 2               # 1 / T_c²

    order = rng.permutation(len(uniq_blocks))
    order = order[np.argsort(-counts[order].sum(axis=1), kind="stable")]
    fold_counts = np.zeros((n_folds, len(classes)))
    assignment: dict[int, int] = {}
    for b in order:
        # Increase of Σ_c (F_fc / T_c)² when block b joins fold f ∝ Σ_c F_fc · B_bc / T_c².
        cost = fold_counts @ (counts[b] * weight)
        cost += 1e-12 * fold_counts.sum(axis=1)          # tie-break: smaller fold first
        f = int(np.argmin(cost))
        fold_counts[f] += counts[b]
        assignment[int(uniq_blocks[b])] = f
    return assignment


def spatial_block_folds(
    pixels: LabelledPixels,
    n_folds: int = 5,
    block_size: int = 16,
    buffer: int = 0,
    seed: int = 0,
) -> list[Fold]:
    """Spatial block K-fold: each block lies entirely in one test fold.

    ``buffer`` (pixels, Chebyshev distance) removes from the training set every pixel within that
    distance of the test blocks' footprint (whole tiles, labelled or not).
    """
    blocks = block_ids(pixels.rows, pixels.cols, pixels.shape, block_size)
    assignment = assign_blocks_to_folds(blocks, pixels.y, n_folds, seed)
    fold_of_pixel = np.array([assignment[int(b)] for b in blocks])

    folds = []
    for f in range(n_folds):
        test = np.nonzero(fold_of_pixel == f)[0]
        train = np.nonzero(fold_of_pixel != f)[0]
        if buffer > 0:
            near = buffer_mask(pixels.shape, block_size, [b for b, ff in assignment.items() if ff == f], buffer)
            train = train[~near[pixels.rows[train], pixels.cols[train]]]
        folds.append(Fold(train, test))
    return folds


def buffer_mask(shape: tuple[int, int], block_size: int, test_blocks: list[int], buffer: int) -> np.ndarray:
    """Boolean image: True within ``buffer`` px (Chebyshev) of the footprint of ``test_blocks``."""
    n_block_cols = -(-shape[1] // block_size)
    footprint = np.zeros(shape, dtype=bool)
    for b in test_blocks:
        r0, c0 = (b // n_block_cols) * block_size, (b % n_block_cols) * block_size
        footprint[r0:r0 + block_size, c0:c0 + block_size] = True
    if buffer <= 0:
        return footprint
    return ndimage.binary_dilation(footprint, structure=np.ones((2 * buffer + 1, 2 * buffer + 1), bool))


# --------------------------------------------------------------------------- few samples
def cap_per_class(train: np.ndarray, y: np.ndarray, n_max: int | None, seed: int = 0) -> np.ndarray:
    """At most ``n_max`` training indices per class, drawn at random (``None`` = keep all)."""
    if n_max is None:
        return np.sort(train)
    rng = np.random.default_rng(seed)
    kept = []
    for c in np.unique(y[train]):
        idx = train[y[train] == c]
        kept.append(idx if len(idx) <= n_max else rng.choice(idx, n_max, replace=False))
    return np.sort(np.concatenate(kept))


def fold_diagnostics(folds: list[Fold], y: np.ndarray) -> list[dict]:
    """Per fold: sizes and the test classes that have no training pixel (unpredictable classes)."""
    out = []
    for i, fold in enumerate(folds):
        train_classes = set(np.unique(y[fold.train]).tolist())
        test_classes = set(np.unique(y[fold.test]).tolist())
        out.append({
            "fold": i,
            "n_train": int(len(fold.train)),
            "n_test": int(len(fold.test)),
            "test_classes_missing_in_train": sorted(test_classes - train_classes),
        })
    return out
