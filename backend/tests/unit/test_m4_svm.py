"""M4 SVM: training examples around seeds, cross-validation grouped by seed, map and rejection."""

import numpy as np
import pytest

from geocore.m4_segmentation.svm import (
    _grouped_folds,
    cross_validate,
    svm_classify,
    training_examples,
)

BANDS = 30


def _scene(seed=0, noise=0.01):
    """West half carbonate-like, east half clay-like, a mixed band in the middle column block."""
    rng = np.random.default_rng(seed)
    wl = np.linspace(0, 1, BANDS)
    a = 0.4 - 0.15 * np.exp(-((wl - 0.8) / 0.05) ** 2)
    b = 0.35 - 0.12 * np.exp(-((wl - 0.55) / 0.05) ** 2)
    cube = np.empty((BANDS, 40, 60))
    cube[:, :, :30] = a[:, None, None]
    cube[:, :, 30:] = b[:, None, None]
    cube[:, :, 28:32] = (0.5 * (a + b))[:, None, None]          # transition: ambiguous
    return cube + noise * rng.standard_normal(cube.shape)


SEEDS = {"Carbonate": [(5, 5), (20, 10), (35, 20)], "Argile": [(5, 50), (20, 45), (35, 40)]}


def test_training_examples_keep_similar_neighbours_and_tag_their_seed():
    x, y, groups, names = training_examples(_scene(), SEEDS, radius=1, max_angle_deg=5)
    assert names == ["Argile", "Carbonate"]
    assert x.shape == (54, BANDS)                               # 6 seeds × 3 × 3, all similar
    assert sorted(np.bincount(groups)) == [9] * 6
    assert set(np.unique(y)) == {0, 1}
    narrow = training_examples(_scene(noise=0.05), SEEDS, radius=1, max_angle_deg=0.5)[0]
    assert len(narrow) < 54                                     # noisy neighbours rejected


def test_grouped_folds_never_split_a_seed():
    x, y, groups, names = training_examples(_scene(), SEEDS)
    for train, test in _grouped_folds(y, groups, 3):
        assert not set(groups[train]) & set(groups[test])
        assert set(y[test]) == {0, 1}                           # stratified by class


def test_classification_map_cross_validation_and_rejection():
    labels, prob, names, report = svm_classify(_scene(), SEEDS, min_probability=0.0)
    carbonate, argile = names.index("Carbonate") + 1, names.index("Argile") + 1
    assert (labels[:, :26] == carbonate).mean() > 0.99
    assert (labels[:, 34:] == argile).mean() > 0.99
    assert report.cv is not None and report.cv["oa"] > 0.95 and report.cv_folds == 3
    assert report.seeds == {"Argile": 3, "Carbonate": 3}
    strict, _, _, _ = svm_classify(_scene(), SEEDS, min_probability=0.9)
    assert (strict[:, 28:32] == 0).mean() > (labels[:, 28:32] == 0).mean()   # mixed pixels left out
    allowed = np.ones((40, 60), bool)
    allowed[:, :10] = False
    masked, _, _, _ = svm_classify(_scene(), {"Carbonate": [(20, 15), (5, 20)],
                                              "Argile": SEEDS["Argile"]}, allowed=allowed)
    assert (masked[:, :10] == 0).all()


def test_one_seed_per_class_trains_but_reports_no_accuracy():
    seeds = {"Carbonate": [(5, 5)], "Argile": [(5, 50)]}
    _, _, _, report = svm_classify(_scene(), seeds)
    assert report.cv is None and report.notes
    x, y, groups, names = training_examples(_scene(), seeds)
    assert cross_validate(x, y, groups, names) is None
    with pytest.raises(ValueError):
        svm_classify(_scene(), {"Carbonate": SEEDS["Carbonate"]})
