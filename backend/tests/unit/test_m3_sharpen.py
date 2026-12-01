"""Hybrid HSI–MSI sharpening (sharpen.py) and its integration in the fusion."""

import json

import numpy as np
import pytest
import rasterio
from pyproj import Transformer
from rasterio.transform import array_bounds, from_bounds, from_origin

from geocore.m3_coregistration.fusion import fuse_to_cog
from geocore.m3_coregistration.grid import common_grid_from_bounds
from geocore.m3_coregistration.model import ShiftModel
from geocore.m3_coregistration.sharpen import (
    FACTOR_LIMITS,
    bin_spectral,
    block_factors,
    fit_hybrid,
    select_backend,
)

# HSI wavelengths: 3 VNIR + 2 in the B11 region + 4 in the B12 region (one absorption dip).
WL = np.array([490.0, 665.0, 840.0, 1550.0, 1650.0, 2160.0, 2205.0, 2250.0, 2330.0])
SHAPE = np.array([0.20, 0.30, 0.40, 0.45, 0.44, 0.42, 0.36, 0.41, 0.39])   # spectral shape
S2_NAMES = ["B02", "B04", "B08", "B11", "B12"]
S2_GAIN = np.array([0.21, 0.30, 0.41, 0.45, 0.40])


def smooth(x, y):
    return 1.0 + 0.25 * np.sin((x - 500_000) / 450) + 0.2 * np.cos((y - 3_620_000) / 600)


def texture(x, y):
    """10 m-scale detail (period 40 m): invisible at 60 m, visible to Sentinel-2."""
    return 1.0 + 0.15 * np.sin(2 * np.pi * x / 40) * np.sin(2 * np.pi * y / 40)


def centers(transform, shape):
    row, col = np.indices(shape, dtype=float)
    return transform.c + (col + 0.5) * transform.a, transform.f + (row + 0.5) * transform.e


@pytest.fixture(scope="module")
def scene():
    shape = (240, 240)
    msi_transform = from_origin(500_000, 3_620_040, 10, 10)
    x, y = centers(msi_transform, shape)
    bounds = array_bounds(*shape, msi_transform)
    to_geo = Transformer.from_crs("EPSG:32629", "EPSG:4326", always_xy=True)
    geo = to_geo.transform_bounds(bounds[0] - 360, bounds[1] - 360,
                                  bounds[2] + 360, bounds[3] + 360)
    hsi_transform = from_bounds(*geo, width=54, height=54)
    lon, lat = centers(hsi_transform, (54, 54))
    nx, ny = Transformer.from_crs("EPSG:4326", "EPSG:32629", always_xy=True).transform(lon, lat)
    truth_brightness = smooth(x, y) * texture(x, y)
    return {
        "msi": (S2_GAIN[:, None, None] * truth_brightness).astype("float32"),
        "msi_transform": tuple(msi_transform)[:6], "msi_crs": "EPSG:32629",
        "msi_band_names": S2_NAMES, "msi_wavelengths_nm": np.array([492, 665, 833, 1610, 2186.0]),
        "hsi": (SHAPE[:, None, None] * smooth(nx, ny)).astype("float32"),
        "hsi_transform": tuple(hsi_transform)[:6], "hsi_crs": "EPSG:4326",
        "hsi_wavelengths_nm": WL, "hsi_good": np.ones(len(WL), bool),
        "hsi_fwhm_nm": np.full(len(WL), 8.5),
        "grid60": common_grid_from_bounds(bounds, "EPSG:32629"),
        "_truth": SHAPE[:, None, None] * truth_brightness,
    }


def fused(scene, path, **kwargs):
    args = {k: v for k, v in scene.items() if not k.startswith("_")}
    model = ShiftModel("translation", np.array([0.0]), np.array([0.0]))
    result = fuse_to_cog(path, **args, model=model, backend="cpu", **kwargs)
    with rasterio.open(result.path) as src:
        data = src.read().astype("float64") / 10_000
    data[data == -0.9999] = np.nan
    return result, data[len(S2_NAMES):]


def test_hybrid_recovers_10m_detail_and_keeps_swir_band_ratios(scene, tmp_path):
    _, bilinear = fused(scene, tmp_path / "b.tif")
    result, hybrid = fused(scene, tmp_path / "h.tif", sharpening="hybrid")
    inner = (slice(None), slice(12, -12), slice(12, -12))      # away from the footprint edge
    truth = scene["_truth"]
    err_b = np.sqrt(np.nanmean((bilinear[inner] - truth[inner]) ** 2))
    err_h = np.sqrt(np.nanmean((hybrid[inner] - truth[inner]) ** 2))
    assert err_h < 0.4 * err_b, (err_h, err_b)
    # SWIR bands of one region share one factor → band ratios (band depths) are unchanged.
    for a, b in ((3, 4), (5, 6), (6, 8), (5, 8)):
        np.testing.assert_allclose(hybrid[a][inner[1:]] / hybrid[b][inner[1:]],
                                   bilinear[a][inner[1:]] / bilinear[b][inner[1:]], rtol=2e-3)
    meta = json.loads(result.bands_json_path.read_text("utf-8"))
    assert meta["sharpening"]["method"] == "hybrid"
    assert meta["sharpening"]["vnir_bands"] == 3 and meta["sharpening"]["swir_bands"] == 6
    assert meta["sharpening"]["backend"].startswith("cpu")
    assert result.sharpening["method"] == "hybrid"


def test_hybrid_equals_bilinear_when_sentinel2_has_no_detail(scene, tmp_path):
    flat = dict(scene)
    x, y = centers(rasterio.Affine(*scene["msi_transform"]), scene["msi"].shape[1:])
    flat["msi"] = (S2_GAIN[:, None, None] * smooth(x, y)).astype("float32")
    _, bilinear = fused(flat, tmp_path / "b.tif")
    _, hybrid = fused(flat, tmp_path / "h.tif", sharpening="hybrid")
    inner = (slice(None), slice(12, -12), slice(12, -12))
    np.testing.assert_allclose(hybrid[inner], bilinear[inner], atol=4e-3)


def test_custom_hsi_band_names_and_invalid_sharpening(scene, tmp_path):
    names = [f"X{i}" for i in range(len(WL))]
    result, _ = fused(scene, tmp_path / "n.tif", hsi_band_names=names)
    meta = json.loads(result.bands_json_path.read_text("utf-8"))
    assert [b["name"] for b in meta["bands"]][len(S2_NAMES):] == names
    assert meta["sharpening"] == {"method": "bilinear", "backend": "cpu (CPU)"}
    with pytest.raises(ValueError, match="sharpening"):
        fused(scene, tmp_path / "bad.tif", sharpening="cubic")


def test_fit_regions_factor_limits_and_fallback():
    rng = np.random.default_rng(0)
    ms = rng.uniform(0.1, 0.5, (5, 20, 20))
    hs = np.stack([ms[2] * 0.9 + 0.01] * 3 + [ms[3]] * 2 + [ms[4]] * 4)
    fit = fit_hybrid(hs, ms, WL, S2_NAMES)
    assert fit.vnir.tolist() == [0, 1, 2] and fit.swir.tolist() == [3, 4, 5, 6, 7, 8]
    assert fit.swir_ms.tolist() == [3, 3, 4, 4, 4, 4] and fit.unsharpened.size == 0
    assert (fit.coef >= 0).all() and fit.vnir_rmse < 1e-3
    # The VNIR pan reproduces the low-resolution band → factor 1 on the low-resolution data.
    f = block_factors(fit, ms, ms)
    np.testing.assert_allclose(f.factor(0), 1.0, atol=1e-5)
    # Extreme ratios are clipped, undefined ones (NaN, zero low-pass) give 1.
    hr, up = ms.copy(), ms.copy()
    hr[4, 0, 0], up[4, 0, 1], hr[4, 0, 2] = 100.0, 0.0, np.nan
    region = block_factors(fit, hr, up).factor(5)
    assert region[0, 0] == pytest.approx(FACTOR_LIMITS[1])
    assert region[0, 1] == 1.0 and region[0, 2] == 1.0
    # Without B11/B12 the SWIR bands stay bilinear; with too few clear pixels VNIR does too.
    fit2 = fit_hybrid(hs, ms[:3], WL, S2_NAMES[:3])
    assert fit2.swir.size == 0 and fit2.unsharpened.tolist() == [3, 4, 5, 6, 7, 8]
    fit3 = fit_hybrid(hs[:, :2, :2], ms[:, :2, :2], WL, S2_NAMES)
    assert fit3.vnir.size == 0 and 0 in fit3.unsharpened
    assert block_factors(fit3, ms, ms).factor(0) is None


def test_bin_spectral_never_crosses_bad_bands():
    wl = np.arange(10) * 7.5 + 2000
    good = np.array([1, 1, 1, 0, 1, 1, 1, 1, 0, 1], bool)
    cube = np.arange(10, dtype="float32")[:, None, None] * np.ones((1, 2, 3), "float32")
    cube[1, 0, 0] = np.nan
    out = bin_spectral(cube, wl, good, np.full(10, 8.0), factor=2)
    assert out.groups == [[0, 1], [2], [4, 5], [6, 7], [9]]
    assert out.names == ["HSI_b001-002", "HSI_b003", "HSI_b005-006", "HSI_b007-008", "HSI_b010"]
    np.testing.assert_allclose(out.wavelengths_nm, [2003.75, 2015, 2033.75, 2048.75, 2067.5])
    np.testing.assert_allclose(out.fwhm_nm, [15.5, 8, 15.5, 15.5, 8])
    assert out.data[0, 0, 0] == 0.0 and out.data[0, 1, 1] == 0.5   # NaN-aware mean
    same = bin_spectral(cube, wl, good, None, factor=1)
    assert len(same.names) == 8 and same.fwhm_nm is None
    with pytest.raises(ValueError):
        bin_spectral(cube, wl, np.zeros(10, bool))


def test_backend_selection():
    assert select_backend("cpu").name == "cpu"
    try:
        import cupy  # noqa: F401
    except ImportError:
        assert select_backend("auto").name == "cpu"
        with pytest.raises(RuntimeError, match="GPU requested"):
            select_backend("gpu")


def test_gpu_matches_cpu(scene, tmp_path):
    """Run only where CuPy and a CUDA device exist (skipped in CI and Docker CPU images)."""
    pytest.importorskip("cupy")
    if select_backend("auto").name != "gpu":
        pytest.skip("no CUDA device")
    args = {k: v for k, v in scene.items() if not k.startswith("_")}
    model = ShiftModel("affine", np.array([0.2, -0.3, 0.1]), np.array([-0.3, 0.5, -0.2]))
    cpu = fuse_to_cog(tmp_path / "c.tif", **args, model=model, sharpening="hybrid", backend="cpu")
    gpu = fuse_to_cog(tmp_path / "g.tif", **args, model=model, sharpening="hybrid", backend="gpu")
    with rasterio.open(cpu.path) as a, rasterio.open(gpu.path) as b:
        assert np.abs(a.read().astype(int) - b.read().astype(int)).max() <= 1   # ≤ 1e-4 reflectance
