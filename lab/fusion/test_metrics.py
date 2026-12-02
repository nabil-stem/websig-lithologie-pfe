"""Sanity tests of the fusion metrics and of the Wald protocol.

Run from lab/:  .venv/Scripts/python.exe -m pytest fusion/test_metrics.py -q
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy import ndimage

from fusion import metrics as m
from fusion import protocol as p

RATIO = 6


@pytest.fixture(scope="module")
def cube() -> np.ndarray:
    """Smooth positive textured cube (48 x 48 x 20) with spatially varying spectra."""
    rng = np.random.default_rng(0)
    abund = ndimage.gaussian_filter(rng.random((48, 48, 3)), sigma=(2, 2, 0)) + 0.1
    endmembers = np.stack([np.linspace(0.2, 0.8, 20), np.linspace(0.7, 0.3, 20),
                           0.5 + 0.2 * np.sin(np.linspace(0, 6, 20))])
    return abund @ endmembers


@pytest.fixture(scope="module")
def wavelengths() -> np.ndarray:
    return np.linspace(400.0, 2500.0, 20)


def test_identical_cubes_are_perfect(cube, wavelengths):
    assert m.sam(cube, cube) == pytest.approx(0.0, abs=1e-5)
    assert m.ergas(cube, cube, RATIO) == 0.0
    assert m.rmse(cube, cube) == 0.0
    assert m.psnr(cube, cube) == np.inf
    assert m.ssim(cube, cube) == pytest.approx(1.0)
    assert m.q_index(cube, cube) == pytest.approx(1.0)
    assert m.cc(cube, cube) == pytest.approx(1.0)
    assert m.scc(cube, cube) == pytest.approx(1.0)


def test_scaled_spectrum_keeps_angle_but_not_radiometry(cube):
    scaled = 1.2 * cube
    assert m.sam(cube, scaled) == pytest.approx(0.0, abs=1e-5)   # same spectral shape
    assert m.rmse(cube, scaled) > 0.0
    # RMSE_b = 0.2 * quadratic mean of band b, so ERGAS = 100/R * 0.2 * sqrt(mean_b(qm_b/mean_b)^2)
    qm, mean = np.sqrt((cube ** 2).mean(axis=(0, 1))), cube.mean(axis=(0, 1))
    expected = 100 / RATIO * 0.2 * np.sqrt(np.mean((qm / mean) ** 2))
    assert m.ergas(cube, scaled, RATIO) == pytest.approx(expected, rel=1e-9)
    flat = np.full((12, 12, 3), 0.5)
    assert m.ergas(flat, 1.2 * flat, RATIO) == pytest.approx(100 / RATIO * 0.2)
    assert m.cc(cube, scaled) == pytest.approx(1.0)              # correlation ignores a gain
    assert m.scc(cube, scaled) == pytest.approx(1.0)
    assert m.q_index(cube, scaled) < 1.0                         # Q sees the gain


def test_constant_offset(cube):
    shifted = cube + 0.05
    assert m.rmse(cube, shifted) == pytest.approx(0.05)
    assert m.cc(cube, shifted) == pytest.approx(1.0)             # correlation ignores an offset
    assert m.scc(cube, shifted) == pytest.approx(1.0)            # Laplacian removes it
    assert m.sam(cube, shifted) > 0.0                            # spectral shape changed
    expected = np.mean(10 * np.log10(cube.max(axis=(0, 1)) ** 2 / 0.05 ** 2))
    assert m.psnr(cube, shifted) == pytest.approx(expected)


def test_sam_known_angle():
    a = np.zeros((1, 1, 2)); a[..., 0] = 1.0
    b = np.zeros((1, 1, 2)); b[..., 0] = 1.0; b[..., 1] = 1.0
    assert m.sam(a, b) == pytest.approx(45.0)


def test_blurrier_is_strictly_worse(cube, wavelengths):
    """More spatial degradation -> every metric strictly worse."""
    mild = ndimage.gaussian_filter(cube, sigma=(1, 1, 0))
    strong = ndimage.gaussian_filter(cube, sigma=(3, 3, 0))
    a, b = (m.full_reference(cube, x, RATIO, wavelengths) for x in (mild, strong))
    for key in ("ERGAS", "RMSE"):
        assert a[key] < b[key]
    for key in ("PSNR_dB", "SSIM", "Q", "CC", "sCC"):
        assert a[key] > b[key]


def test_noise_is_worse_than_no_noise(cube):
    rng = np.random.default_rng(1)
    noisy = cube + 0.02 * rng.standard_normal(cube.shape)
    assert m.sam(cube, noisy) > 0.1
    assert m.ssim(cube, noisy) < 1.0
    assert m.psnr(cube, noisy) < 60.0


def test_band_depth_agreement_and_feature_selection(cube, wavelengths):
    assert m.usable_features(np.linspace(430, 860, 103)) == []       # Pavia: no shoulder pair
    keys = m.usable_features(np.linspace(400, 2500, 224))
    assert {"fe3_900", "aloh_2205", "co3_2330"} <= set(keys)
    wl = np.linspace(400, 2500, 224)
    rng = np.random.default_rng(2)
    spectra = 0.3 + 0.1 * rng.random((30, 30, 1)) - 0.05 * np.exp(
        -0.5 * ((wl - 2205) / 15) ** 2) * rng.random((30, 30, 1))
    same = m.band_depth_agreement(spectra, spectra, wl)
    assert all(v["r"] == pytest.approx(1.0) and v["rmse"] == 0 for v in same.values())


def test_qnr_perfect_on_consistent_pair(cube):
    """A fused cube equal to the truth whose degradation is the LR input has a QNR near 1."""
    lr = p.degrade(cube, RATIO, sigma=None)
    ms = cube[..., :4]
    out = m.qnr(cube, lr, ms, p.degrade(ms, RATIO, sigma=None), RATIO, lr_block=4)
    assert 0.0 <= out["D_lambda"] < 0.2 and 0.0 <= out["D_s"] < 0.2
    assert out["QNR"] == pytest.approx((1 - out["D_lambda"]) * (1 - out["D_s"]))
    same = m.qnr(np.repeat(np.repeat(lr, RATIO, 0), RATIO, 1), lr, ms,
                 p.degrade(ms, RATIO, sigma=None), RATIO, lr_block=4)
    assert same["D_lambda"] < out["D_lambda"] + 0.05   # nearest upsampling keeps band relations


# ------------------------------------------------------------------------------------------------
# Protocol

def test_degradation_preserves_constant_and_shapes():
    flat = np.full((60, 36, 3), 0.4)
    for sigma in (None, p.mtf_sigma()):
        lr = p.degrade(flat, RATIO, sigma)
        assert lr.shape == (10, 6, 3)
        assert np.allclose(lr, 0.4)


def test_mtf_sigma_gives_requested_nyquist_gain():
    sigma = p.mtf_sigma(6, 0.25)
    gain = np.exp(-2 * np.pi ** 2 * sigma ** 2 * (1 / 12) ** 2)
    assert gain == pytest.approx(0.25)


def test_s2_band_selection():
    assert p.s2_bands_in_range(np.linspace(430, 860, 103)) == ["B02", "B03", "B04",
                                                                "B05", "B06", "B07"]
    assert len(p.s2_bands_in_range(np.linspace(400, 2500, 224))) == 10


def test_srf_rows_sum_to_one_and_flat_spectrum_is_preserved():
    wl = np.linspace(400, 2500, 224)
    names = p.s2_bands_in_range(wl)
    srf = p.spectral_response(wl, names)
    assert np.allclose(srf.sum(axis=1), 1.0)
    pair = p.simulate("flat", np.full((24, 24, 224), 0.3), wl)
    assert np.allclose(pair.msi_hr, 0.3) and np.allclose(pair.hsi_lr, 0.3)
    assert pair.hsi_lr.shape == (4, 4, 224) and pair.msi_hr.shape == (24, 24, 10)


def test_cuprite_cube_used_by_the_benchmark_is_spatially_coherent():
    """Guards the pixel-order fix of run_benchmark.cuprite_scene (shared loader scrambles columns)."""
    from common import datasets
    if not (datasets.DATA / "Cuprite.mat").exists():
        pytest.skip("Cuprite.mat not downloaded")
    from fusion.run_benchmark import cuprite_scene

    band = cuprite_scene().cube[..., 60]
    lag1_rows = np.corrcoef(band[1:].ravel(), band[:-1].ravel())[0, 1]
    lag1_cols = np.corrcoef(band[:, 1:].ravel(), band[:, :-1].ravel())[0, 1]
    assert lag1_rows > 0.9 and lag1_cols > 0.9
