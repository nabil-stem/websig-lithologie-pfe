"""Offline M3 scientific acceptance tests on small synthetic data."""

import json
import time

import numpy as np
import pandas as pd
import pytest
from numpy.testing import assert_allclose
from scipy.ndimage import fourier_shift, gaussian_filter

from geocore.m3_coregistration import (
    S2_BANDS,
    ShiftModel,
    apply_shift,
    common_grid_from_bounds,
    filter_windows,
    fit_model,
    measure_windows,
    phase_correlation,
    prepare,
    register_grids,
    residual_rmse_px,
    rmse_px,
    select_model,
    snap_bounds,
    synthesize_band,
    whiten,
)


def scene(seed=7, size=384, sigma=2.0):
    rng = np.random.default_rng(seed)
    image = gaussian_filter(rng.normal(size=(size, size)), sigma, mode="wrap")
    return image / image.std()


def displaced(image, dy=0.37, dx=-0.28):
    return np.fft.ifft2(fourier_shift(np.fft.fft2(image), (dy, dx))).real


def measurements(dy, dx, rows=None, cols=None):
    n = len(dy)
    return pd.DataFrame({
        "row_center_px": np.arange(n) * 64 if rows is None else rows,
        "col_center_px": np.zeros(n) if cols is None else cols,
        "dy_px": dy, "dx_px": dx, "r": np.full(n, 0.95),
    })


def test_common_grid_and_snapping():
    bounds = (686941, 3608701, 734639, 3648539)
    assert snap_bounds(bounds, 60) == (686940, 3608700, 734640, 3648540)
    grid = common_grid_from_bounds(bounds, "EPSG:32629")
    assert (grid.width, grid.height) == (795, 664)
    assert grid.transform == (60.0, 0, 686940, 0, -60.0, 3648540)
    assert snap_bounds((-61, -1, 1, 61), 60) == (-120, -60, 60, 120)
    with pytest.raises(AttributeError):
        grid.width = 1


@pytest.mark.parametrize("step", [0, -1, np.nan, np.inf])
def test_invalid_grid_step(step):
    with pytest.raises(ValueError):
        snap_bounds((0, 0, 1, 1), step)


def test_synthetic_band_good_flags_nanmean_and_endpoints():
    cube = np.array([[[1., np.nan]], [[100., 100.]], [[5., 7.]], [[99., 99.]]])
    original = cube.copy()
    wavelengths = np.array([650, 660, 670, 680])
    result = synthesize_band(cube, wavelengths, 660, 20, np.array([1, 0, 1, 1]))
    assert_allclose(result, [[3, 7]])
    assert_allclose(cube, original)
    assert S2_BANDS["B04"] == (664.9, 31, 10)
    assert S2_BANDS["B08"] == (832.9, 106, 10)
    with pytest.raises(ValueError, match="no good bands"):
        synthesize_band(cube, wavelengths, 900, 10)
    with pytest.raises(ValueError, match="no good bands"):
        synthesize_band(cube, wavelengths, 660, 20, np.zeros(4, bool))
    assert np.isnan(synthesize_band(np.full((2, 1, 1), np.nan), [650, 660], 655, 20)).all()


def test_preparation_and_gaussian_whitening():
    image = np.arange(256., dtype=float).reshape(16, 16)
    image[2, 3] = np.nan
    original = image.copy()
    prepared = prepare(image)
    assert np.isfinite(prepared).all()
    assert_allclose(image, original)
    assert prepared[0, 0] == 0
    spectrum = np.fft.fft2(prepared)
    fy = np.fft.fftfreq(16)[:, None]
    fx = np.fft.fftfreq(16)[None, :]
    expected = spectrum / (np.abs(spectrum) + 1e-12) * np.exp(-(fx**2 + fy**2) / (2 * .15**2))
    assert_allclose(whiten(prepared), np.fft.ifft2(expected).real)


@pytest.mark.parametrize("dy,dx", [(0.37, -0.28), (-0.43, 0.61), (0., 0.)])
def test_shift_sign_and_bilinear_correction(dy, dx):
    reference = scene(size=128)
    moving = displaced(reference, dy, dx)
    measured_dy, measured_dx, quality = phase_correlation(reference, moving)
    assert_allclose([measured_dy, measured_dx], [dy, dx], atol=0.03)
    assert np.isfinite(quality)
    model = ShiftModel("translation", np.array([measured_dy]), np.array([measured_dx]))
    corrected = apply_shift(moving, model)
    assert np.corrcoef(reference[8:-8, 8:-8].ravel(), corrected[8:-8, 8:-8].ravel())[0, 1] > .99
    assert_allclose(model.evaluate([0, 10], 0), [[measured_dy] * 2, [measured_dx] * 2])


def test_weighted_beats_unweighted_on_noisy_aliased_case():
    errors = {"weighted": [], "unweighted": []}
    truth = np.array([0.37, -0.28])
    for seed in range(7):
        rng = np.random.default_rng(seed)
        reference = scene(seed=seed, size=128, sigma=1.0)
        moving = displaced(reference, *truth)
        # Sample a continuous signal above Nyquist: its alias has a different
        # apparent displacement than the smooth, correctly sampled component.
        rows, cols = np.indices(reference.shape)
        phase = rng.uniform(0, 2 * np.pi)
        reference += .3 * np.sin(2 * np.pi * (.64 * rows + .58 * cols) + phase)
        moving += .3 * np.sin(
            2 * np.pi * (.64 * (rows - truth[0]) + .58 * (cols - truth[1])) + phase
        )
        reference = reference + rng.normal(0, .15, reference.shape)
        moving = moving + rng.normal(0, .15, moving.shape)
        for name, fc in (("weighted", .15), ("unweighted", None)):
            measured = np.array(phase_correlation(reference, moving, fc=fc)[:2])
            errors[name].append(np.linalg.norm(measured - truth))
    assert np.median(errors["weighted"]) < np.median(errors["unweighted"]), errors


def test_invalid_windows_and_robust_outliers():
    reference = scene(size=256)
    moving = displaced(reference)
    moving[:128, :128] = np.nan
    table = measure_windows(reference, moving, size_px=128, stride_px=128)
    assert table.columns.tolist() == [
        "row_center_px", "col_center_px", "valid_fraction", "dy_px", "dx_px", "quality", "r",
    ]
    assert np.isnan(table.loc[0, "dy_px"])
    assert table.loc[0, "valid_fraction"] == 0
    assert table["dy_px"].notna().sum() == 3
    m = measurements([.1] * 10 + [9., .1, np.nan], [-.2] * 10 + [-4., -.2, 0])
    m.loc[11, "r"] = .1
    reliable = filter_windows(m)
    assert reliable.dtype == bool
    assert reliable.tolist() == [True] * 10 + [False] * 3
    assert not filter_windows(m.iloc[0:0]).any()
    assert measure_windows(reference[:32, :32], moving[:32, :32]).empty


def test_corrupted_patches_rejected():
    reference = scene(size=256)
    moving = displaced(reference)
    moving[:128, :128] = scene(seed=100, size=128)
    m = measure_windows(reference, moving, size_px=128, stride_px=128)
    assert filter_windows(m).tolist() == [False, True, True, True]


def test_affine_selection_and_scaling():
    rows, cols = np.indices((5, 5)) * 64 + 64
    rows, cols = rows.ravel(), cols.ravel()
    dy = .2 + .15 * cols / 100 - .08 * rows / 100
    dx = -.3 - .07 * cols / 100 + .12 * rows / 100
    m = measurements(dy, dx, rows, cols)
    model, selection = select_model(m)
    assert model.kind == "affine"
    assert selection["affine_gain_pct"] > 20
    assert_allclose(model.coef_dy, [.2, .15, -.08], atol=1e-12)
    assert_allclose(model.coef_dx, [-.3, -.07, .12], atol=1e-12)
    assert residual_rmse_px(model, m) < 1e-12
    assert_allclose(model.evaluate(rows, cols), [dy, dx])
    sparse_model, _ = select_model(m.iloc[:8])
    assert sparse_model.kind == "translation"


def test_translation_parsimony_degenerate_positions_and_rmse():
    m = measurements([.1] * 12, [-.2] * 12)
    model, selection = select_model(m)
    assert model.kind == "translation"
    assert np.isfinite(selection["affine_residual_px"])
    assert residual_rmse_px(model, m) < 1e-12
    assert rmse_px([3, 0], [4, 0]) == pytest.approx(np.sqrt(12.5))
    with pytest.raises(ValueError, match="constrain"):
        fit_model(m, "affine")


def test_affine_correction_is_single_bilinear_sampling_and_nan_outside():
    rows, cols = np.indices((16, 16), dtype=float)
    image = 2 * rows + 3 * cols
    model = ShiftModel("affine", np.array([.2, .01, .02]), np.array([.3, -.01, .01]))
    corrected = apply_shift(image, model)
    dy, dx = model.evaluate(rows, cols)
    assert_allclose(corrected[:-1, :-1], (image + 2 * dy + 3 * dx)[:-1, :-1])
    assert np.isnan(corrected[-1]).all()
    assert np.isnan(corrected[:, -1]).all()


def test_registration_accuracy_report_holdout_and_progress():
    start = time.perf_counter()
    reference = scene()
    moving = displaced(reference) + np.random.default_rng(12).normal(0, .01, reference.shape)
    original = moving.copy()
    events = []
    result = register_grids(
        reference, moving, resolution_m=60, progress=lambda *args: events.append(args),
    )
    assert time.perf_counter() - start < 30
    assert result.model.kind == "translation"
    estimate = result.model.evaluate(192, 192)
    assert np.linalg.norm(np.array(estimate) - [.37, -.28]) <= .05
    assert_allclose(moving, original)
    report = result.report
    json.dumps(report, allow_nan=False)
    assert report["holdout"] is not None
    assert report["holdout"]["fit_windows"] >= 3
    assert report["holdout"]["holdout_windows"] >= 3
    assert report["rmse"]["after_px"] < report["rmse"]["before_px"]
    assert report["shift_at_center"]["north_m"] == pytest.approx(-float(estimate[0]) * 60)
    assert report["shift_at_center"]["east_m"] == pytest.approx(float(estimate[1]) * 60)
    m = result.measurements
    row = ((m["row_center_px"] - 64) / 64).astype(int)
    col = ((m["col_center_px"] - 64) / 64).astype(int)
    assert (m["split"].to_numpy() == np.where((row + col) % 2 == 0, "fit", "holdout")).all()
    reliable = m[m["reliable"]]
    fit = reliable[reliable["split"] == "fit"]
    validation = reliable[reliable["split"] == "holdout"]
    expected_error = residual_rmse_px(fit_model(fit, result.model.kind), validation)
    assert report["holdout"]["holdout_residual_px"] == pytest.approx(expected_error)
    values = [event[0] for event in events]
    assert values == sorted(values)
    assert values[0] == 0 and values[-1] == 1
    assert {event[1] for event in events} == {
        "windows_before", "model", "correction", "windows_after",
    }
    after = measure_windows(reference, result.corrected)
    compared = reliable.merge(after, on=["row_center_px", "col_center_px"], suffixes=("_b", "_a"))
    compared = compared.dropna(subset=["dy_px_a", "dx_px_a", "r_a"])
    assert report["rmse"]["windows_compared"] == len(compared)
    assert report["rmse"]["before_px"] == pytest.approx(rmse_px(compared.dy_px_b, compared.dx_px_b))
    assert report["rmse"]["after_px"] == pytest.approx(rmse_px(compared.dy_px_a, compared.dx_px_a))


@pytest.mark.parametrize("holdout", [True, False])
def test_small_scene_holdout_unavailable_or_disabled(holdout):
    reference = scene(size=128)
    result = register_grids(
        reference, displaced(reference), resolution_m=np.float32(60), holdout=holdout,
    )
    assert result.report["holdout"] is None
    assert any("Holdout" in limitation for limitation in result.report["limitations"])
    json.dumps(result.report, allow_nan=False)


@pytest.mark.parametrize("kind", ["constant", "invalid", "small"])
def test_registration_rejects_missing_measurements(kind):
    image = np.ones((128, 128))
    if kind == "invalid":
        image[:] = np.nan
    elif kind == "small":
        image = image[:32, :32]
    with pytest.raises(ValueError, match="no reliable"):
        register_grids(image, image, resolution_m=60)


def test_invalid_inputs_raise_clear_errors():
    with pytest.raises(ValueError):
        phase_correlation(np.zeros((4, 4)), np.zeros((4, 5)))
    with pytest.raises(ValueError):
        phase_correlation(np.ones((4, 4)), np.ones((4, 4)))
    with pytest.raises(ValueError):
        prepare(np.full((4, 4), np.nan))
    with pytest.raises(ValueError):
        whiten(np.ones((4, 4)), fc=0)
    with pytest.raises(ValueError):
        measure_windows(np.ones((4, 4)), np.ones((4, 4)), stride_px=0)
    with pytest.raises(ValueError):
        register_grids(np.ones((4, 4)), np.ones((4, 4)), resolution_m=0)
