"""Tests of the C4 cross-validation splitters (synthetic label maps, no data files needed).

Run from ``lab/``:  ``.venv/Scripts/python.exe -m pytest classification -q``
"""

from __future__ import annotations

import numpy as np
import pytest

from spatial_cv import (
    LabelledPixels,
    block_ids,
    buffer_mask,
    cap_per_class,
    fold_diagnostics,
    labelled_pixels,
    random_stratified_folds,
    spatial_block_folds,
)


@pytest.fixture
def pixels() -> LabelledPixels:
    """60 × 45 map: 4 classes in vertical/horizontal bands, some unlabelled pixels."""
    rng = np.random.default_rng(1)
    labels = np.zeros((60, 45), dtype=int)
    labels[:, :15] = 1
    labels[:, 15:30] = 2
    labels[:30, 30:] = 3
    labels[30:, 30:] = 4
    labels[rng.random(labels.shape) < 0.3] = 0           # 30 % unlabelled
    return labelled_pixels(labels)


def _check_partition(folds, n):
    tests = np.concatenate([f.test for f in folds])
    assert len(tests) == n and len(np.unique(tests)) == n          # each pixel tested exactly once
    for f in folds:
        assert len(np.intersect1d(f.train, f.test)) == 0           # no pixel in train and test
        assert len(np.unique(f.train)) == len(f.train)


def test_labelled_pixels_excludes_zero_and_filters_classes(pixels):
    assert (pixels.y > 0).all()
    labels = np.array([[0, 1, 2], [3, 0, 1]])
    p = labelled_pixels(labels, classes=[1, 3])
    assert sorted(p.y.tolist()) == [1, 1, 3]


def test_random_folds_partition_and_stratify(pixels):
    folds = random_stratified_folds(pixels.y, n_folds=5, seed=0)
    _check_partition(folds, len(pixels.y))
    for f in folds:  # without buffer, train = complement of test
        assert len(f.train) + len(f.test) == len(pixels.y)
        share = np.bincount(pixels.y[f.test], minlength=5)[1:] / np.bincount(pixels.y, minlength=5)[1:]
        assert np.allclose(share, 0.2, atol=0.02)


def test_spatial_folds_partition_and_keep_blocks_whole(pixels):
    folds = spatial_block_folds(pixels, n_folds=4, block_size=8, seed=3)
    _check_partition(folds, len(pixels.y))
    blocks = block_ids(pixels.rows, pixels.cols, pixels.shape, 8)
    fold_of = np.empty(len(pixels.y), int)
    for i, f in enumerate(folds):
        fold_of[f.test] = i
        assert len(f.train) + len(f.test) == len(pixels.y)
        # no block shared between the train and test sides
        assert not set(blocks[f.train]) & set(blocks[f.test])
    for b in np.unique(blocks):
        assert len(np.unique(fold_of[blocks == b])) == 1                # block entirely in one fold


def test_spatial_folds_are_roughly_balanced_per_class(pixels):
    folds = spatial_block_folds(pixels, n_folds=4, block_size=8, seed=0)
    for c in range(1, 5):
        per_fold = [np.sum(pixels.y[f.test] == c) for f in folds]
        assert min(per_fold) > 0
        assert max(per_fold) / np.sum(per_fold) < 0.45                   # target 0.25


def test_buffer_removes_training_neighbours_of_test_blocks(pixels):
    buffer = 3
    plain = spatial_block_folds(pixels, n_folds=4, block_size=8, seed=0)
    buffered = spatial_block_folds(pixels, n_folds=4, block_size=8, buffer=buffer, seed=0)
    for f0, f1 in zip(plain, buffered):
        np.testing.assert_array_equal(f0.test, f1.test)                  # test set unchanged
        assert set(f1.train) <= set(f0.train) and len(f1.train) < len(f0.train)
        tr = np.c_[pixels.rows[f1.train], pixels.cols[f1.train]]
        te = np.c_[pixels.rows[f1.test], pixels.cols[f1.test]]
        cheb = np.abs(tr[:, None, :] - te[None, :, :]).max(axis=2).min(axis=1)
        assert cheb.min() > buffer                                       # no train pixel within buffer
        # only pixels close to the test tiles were removed
        removed = np.setdiff1d(f0.train, f1.train)
        rm = np.c_[pixels.rows[removed], pixels.cols[removed]]
        cheb_rm = np.abs(rm[:, None, :] - te[None, :, :]).max(axis=2).min(axis=1)
        assert cheb_rm.max() <= buffer + 8      # near a test tile ⇒ within buffer + block of a test pixel


def test_buffer_mask_dilates_footprint():
    m = buffer_mask((20, 20), 5, [0], 2)          # tile rows 0–4, cols 0–4 → dilated to 0–6
    assert m[:7, :7].all() and not m[7:, :].any() and not m[:, 7:].any()


def test_cap_per_class_respects_cap_and_subset(pixels):
    train = random_stratified_folds(pixels.y, 5, seed=0)[0].train
    for n in (1, 10, 30):
        kept = cap_per_class(train, pixels.y, n, seed=0)
        assert set(kept) <= set(train)
        counts = np.bincount(pixels.y[kept], minlength=5)[1:]
        avail = np.bincount(pixels.y[train], minlength=5)[1:]
        np.testing.assert_array_equal(counts, np.minimum(avail, n))
    np.testing.assert_array_equal(cap_per_class(train, pixels.y, None), np.sort(train))


def test_cap_keeps_small_classes_whole():
    y = np.array([1] * 5 + [2] * 50)
    kept = cap_per_class(np.arange(55), y, 10, seed=0)
    assert np.sum(y[kept] == 1) == 5 and np.sum(y[kept] == 2) == 10


def test_reproducible_with_seed_and_varies_otherwise(pixels):
    a = spatial_block_folds(pixels, n_folds=4, block_size=8, buffer=2, seed=7)
    b = spatial_block_folds(pixels, n_folds=4, block_size=8, buffer=2, seed=7)
    for fa, fb in zip(a, b):
        np.testing.assert_array_equal(fa.train, fb.train)
        np.testing.assert_array_equal(fa.test, fb.test)
    r1 = random_stratified_folds(pixels.y, 5, seed=1)
    r2 = random_stratified_folds(pixels.y, 5, seed=1)
    r3 = random_stratified_folds(pixels.y, 5, seed=2)
    assert all(np.array_equal(x.test, z.test) for x, z in zip(r1, r2))
    assert not all(np.array_equal(x.test, z.test) for x, z in zip(r1, r3))
    train = r1[0].train
    np.testing.assert_array_equal(cap_per_class(train, pixels.y, 10, 5), cap_per_class(train, pixels.y, 10, 5))


def test_diagnostics_flag_class_confined_to_one_block():
    labels = np.ones((32, 32), dtype=int)
    labels[:8, :8] = 2                          # class 2 lives in a single 8×8 block
    p = labelled_pixels(labels)
    folds = spatial_block_folds(p, n_folds=4, block_size=8, seed=0)
    diag = fold_diagnostics(folds, p.y)
    assert sum(2 in d["test_classes_missing_in_train"] for d in diag) == 1
