"""Offline synthetic checks for spectral distances and both propagation methods."""

import numpy as np
import pytest

from geocore.m4_segmentation import (
    class_references,
    grow_regions,
    random_walker_segment,
    spectral_angle,
    weighted_distance,
)


@pytest.fixture
def scene():
    rng = np.random.default_rng(2026)
    shapes = np.array([[0.2, 0.4, 0.7, 0.6, 0.3, 0.2],
                       [0.7, 0.5, 0.2, 0.2, 0.4, 0.7],
                       [0.2, 0.2, 0.3, 0.7, 0.6, 0.4],
                       [0.8, 0.2, 0.8, 0.2, 0.8, 0.2]])
    truth = np.zeros((36, 54), dtype=np.int16)
    for code, start in enumerate((2, 18, 34), 1):
        truth[2:26, start:start + 16] = code
    cube = shapes[np.where(truth > 0, truth - 1, 3)].transpose(2, 0, 1).copy()
    cube[:, 30:34, 3:7] = shapes[0, :, None, None]
    cube *= rng.uniform(0.95, 1.05, size=truth.shape)
    cube += rng.normal(0, 0.0005, cube.shape)
    seeds = {"Argile": [(10, 10)], "Calcaire": [(10, 26)], "Phosphate": [(10, 42)]}
    return cube, truth, seeds


def test_sam_brightness_and_weighted_rms():
    ref = np.array([0.2, 0.5, 0.8])
    cube = (ref * 1.3)[:, None, None]
    assert spectral_angle(cube, ref)[0, 0] == pytest.approx(0, abs=2e-8)
    assert weighted_distance(cube, ref)[0, 0] > 0.1
    weights = np.array([1, 2, 3])
    expected = np.sqrt(np.sum(weights * (0.3 * ref) ** 2) / weights.sum())
    assert weighted_distance(cube, ref, weights)[0, 0] == pytest.approx(expected)


def test_distances_invalid_bands_and_zero_norm():
    cube = np.array([[[1.0, 0, np.nan]], [[2.0, 0, 2]], [[np.nan, np.nan, np.nan]]])
    ref = np.array([1.0, 2.0, np.nan])
    mask = np.array([True, True, False])
    result = spectral_angle(cube, ref, mask)
    assert result[0, 0] == pytest.approx(0, abs=2e-8)
    assert np.isnan(result[0, 1:]).all()
    assert np.isnan(spectral_angle(cube, ref)).all()
    assert weighted_distance(cube, ref, band_mask=mask)[0, 0] == 0
    with pytest.raises(ValueError):
        weighted_distance(cube, ref, [-1, 1, 1])
    with pytest.raises(ValueError):
        spectral_angle(cube, ref, [False, False, False])


def test_references_are_nanmean_and_do_not_mutate():
    cube = np.array([[[1.0, 3]], [[2.0, np.nan]], [[9.0, 8]]])
    original = cube.copy()
    references = class_references(cube, {"B": [(0, 0), (0, 1)]}, [True, True, False])
    np.testing.assert_allclose(references["B"], [2, 2, np.nan])
    np.testing.assert_equal(cube, original)


@pytest.mark.parametrize("metric,threshold", [("sam", 0.08), ("weighted", 0.06)])
def test_growth_accuracy_connectivity_and_allowed(scene, metric, threshold):
    cube, truth, seeds = scene
    allowed = np.ones(truth.shape, dtype=bool)
    allowed[5:8, 5:8] = False
    original = cube.copy()
    labels, names = grow_regions(cube, seeds, metric=metric, threshold=threshold, allowed=allowed)
    assert labels.dtype == np.int16
    assert names == sorted(seeds)
    for code in range(1, 4):
        assert np.mean(labels[(truth == code) & allowed] == code) >= 0.95
    assert not labels[30:34, 3:7].any()
    assert not labels[~allowed].any()
    np.testing.assert_equal(cube, original)


def test_growth_frontier_competition_and_ties():
    cube = np.array([[[0.0, 0.8, 1.0]]])
    labels, names = grow_regions(cube, {"B": [(0, 2)], "A": [(0, 0)]},
                                 metric="weighted", threshold=1)
    assert names == ["A", "B"]
    assert labels.tolist() == [[1, 2, 2]]
    cube[0, 0, 1] = 0.5
    labels, _ = grow_regions(cube, {"B": [(0, 2)], "A": [(0, 0)]},
                             metric="weighted", threshold=1)
    assert labels.tolist() == [[1, 1, 2]]


def test_growth_connectivity_limit_nodata_and_bad_bands():
    cube = np.ones((3, 5, 5))
    cube[2] = np.nan
    mask = [True, True, False]
    allowed = np.eye(5, dtype=bool)
    four, _ = grow_regions(cube, {"P": [(0, 0)]}, allowed=allowed,
                           connectivity=4, band_mask=mask)
    eight, _ = grow_regions(cube, {"P": [(0, 0)]}, allowed=allowed,
                            connectivity=8, band_mask=mask, max_pixels_per_class=3)
    assert np.count_nonzero(four) == 1
    assert np.count_nonzero(eight) == 3
    cube[:, 2, 2] = np.nan
    labels, _ = grow_regions(cube, {"P": [(0, 0), (2, 2), (-1, 0)]}, band_mask=mask)
    assert labels[2, 2] == 0


@pytest.mark.parametrize("algorithm", [grow_regions, random_walker_segment])
def test_conflicting_seeds_rejected(algorithm):
    with pytest.raises(ValueError, match="même pixel"):
        algorithm(np.ones((2, 4, 4)), {"A": [(1, 1)], "B": [(1, 1)]})


def test_random_walker_accuracy_and_probability(scene):
    cube, truth, seeds = scene
    allowed = np.ones(truth.shape, dtype=bool)
    allowed[5:8, 5:8] = False
    cube[:, 0, 0] = np.nan
    labels, probability, names = random_walker_segment(cube, seeds, allowed=allowed)
    assert names == sorted(seeds)
    for code in range(1, 4):
        assert np.mean(labels[(truth == code) & allowed] == code) >= 0.90
    assert np.isfinite(probability).all()
    assert ((probability >= 0) & (probability <= 1)).all()
    assert not labels[~allowed].any()
    assert labels[0, 0] == probability[0, 0] == 0
    for code, name in enumerate(names, 1):
        row, col = seeds[name][0]
        assert labels[row, col] == code
        assert probability[row, col] == 1


def test_random_walker_one_class_error():
    message = "^Random Walker nécessite au moins deux classes de graines$"
    with pytest.raises(ValueError, match=message):
        random_walker_segment(np.ones((3, 4, 4)), {"P": [(0, 0)]})


def test_random_walker_constant_scene_probability_cutoff():
    cube = np.ones((2, 5, 9))
    seeds = {"A": [(2, 0)], "B": [(2, 8)]}
    labels, probability, _ = random_walker_segment(cube, seeds, min_probability=0.8)
    assert probability[2, 4] == pytest.approx(0.5, abs=0.01)
    assert labels[2, 4] == 0
    assert labels[2, 0] == 1
    assert labels[2, 8] == 2


def test_random_walker_disconnected_components_and_nonconsecutive_codes():
    cube = np.ones((3, 7, 13))
    cube[:, :, 3] = np.nan
    cube[:, :, 9] = np.nan
    allowed = np.ones((7, 13), bool)
    allowed[:, 11] = False
    seeds = {"A": [(3, 0)], "B": [(1, 5)], "C": [(5, 7)]}
    labels, probability, _ = random_walker_segment(cube, seeds, allowed=allowed)
    assert np.all(labels[:, :3] == 1)
    assert set(np.unique(labels[:, 4:9])) == {2, 3}
    assert not labels[:, 10:].any()
    assert not probability[:, 10:].any()


def test_random_walker_all_marked_and_band_mask():
    cube = np.ones((2, 1, 2))
    cube[1] = np.nan
    labels, probability, _ = random_walker_segment(
        cube, {"A": [(0, 0)], "B": [(0, 1)]}, band_mask=[True, False]
    )
    assert labels.tolist() == [[1, 2]]
    assert probability.tolist() == [[1, 1]]


def test_random_walker_iterative_solver_on_larger_window():
    rng = np.random.default_rng(15)
    cube = np.empty((3, 66, 66))
    cube[:, :, :33] = np.array([0.2, 0.5, 0.8])[:, None, None]
    cube[:, :, 33:] = np.array([0.8, 0.5, 0.2])[:, None, None]
    cube += rng.normal(0, 0.001, cube.shape)
    labels, probability, _ = random_walker_segment(cube, {"A": [(33, 10)], "B": [(33, 55)]})
    assert np.mean(labels[:, :33] == 1) >= 0.95
    assert np.mean(labels[:, 33:] == 2) >= 0.95
    assert np.isfinite(probability).all()
