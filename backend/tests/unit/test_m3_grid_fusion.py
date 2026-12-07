"""Offline synthetic checks of common grids and the moving(p+d) fusion convention."""

import json

import numpy as np
import pytest
import rasterio
import scipy.ndimage
from pyproj import Transformer
from rasterio.transform import Affine, array_bounds, from_bounds, from_origin

from geocore.m3_coregistration import fusion
from geocore.m3_coregistration.fusion import fuse_to_cog
from geocore.m3_coregistration.grid import common_grid_from_bounds
from geocore.m3_coregistration.grid_build import build_common_grids
from geocore.m3_coregistration.model import ShiftModel


def field(x, y):
    return 0.35 + 0.06 * np.sin((x - 500_000) / 450) + 0.05 * np.cos((y - 3_620_000) / 600)


def centers(transform, shape):
    row, col = np.indices(shape, dtype=float)
    return transform.c + (col + 0.5) * transform.a, transform.f + (row + 0.5) * transform.e


def translation(dy=0.0, dx=0.0):
    return ShiftModel("translation", np.array([dy]), np.array([dx]))


@pytest.fixture(scope="module")
def scene():
    shape = (240, 240)
    msi_transform = from_origin(500_003, 3_620_017, 10, 10)
    x, y = centers(msi_transform, shape)
    bounds = array_bounds(*shape, msi_transform)
    to_geographic = Transformer.from_crs("EPSG:32629", "EPSG:4326", always_xy=True)
    # Pad the native footprint so both signs of subpixel shifts remain supported.
    geographic_bounds = to_geographic.transform_bounds(
        bounds[0] - 360, bounds[1] - 360, bounds[2] + 360, bounds[3] + 360,
    )
    hsi_transform = from_bounds(*geographic_bounds, width=54, height=54)
    lon, lat = centers(hsi_transform, (54, 54))
    native_x, native_y = Transformer.from_crs(
        "EPSG:4326", "EPSG:32629", always_xy=True,
    ).transform(lon, lat)
    native_field = field(native_x, native_y)
    hsi = np.stack([
        native_field, np.full_like(native_field, 99),
        native_field + 0.08, 0.5 * native_field + 0.04,
    ]).astype("float32")
    return {
        "msi": np.stack([field(x, y) + 0.04, 0.8 * field(x, y)]).astype("float32"),
        "msi_transform": tuple(msi_transform)[:6], "msi_crs": "EPSG:32629",
        "msi_band_names": ["B08", "B04"], "msi_wavelengths_nm": np.array([832.9, 664.9]),
        "hsi": hsi, "hsi_transform": tuple(hsi_transform)[:6], "hsi_crs": "EPSG:4326",
        "hsi_wavelengths_nm": np.array([800.0, 820.0, 850.0, 2200.0]),
        "hsi_good": np.array([True, False, True, True]),
        "hsi_fwhm_nm": np.array([8.0, 8.0, 9.0, 10.0]),
        "grid60": common_grid_from_bounds(bounds, "EPSG:32629"),
    }


def common(scene, **kwargs):
    return build_common_grids(
        scene["msi"][0], scene["msi_transform"], scene["msi_crs"],
        scene["hsi"], scene["hsi_transform"], scene["hsi_crs"],
        scene["hsi_wavelengths_nm"], scene["hsi_good"], **kwargs,
    )


def test_common_grid_smooth_geographic_hsi_and_snapping(scene):
    msi_before, hsi_before = scene["msi"].copy(), scene["hsi"].copy()
    result = common(scene)
    assert result.grid == scene["grid60"]
    assert result.grid.x_min % 60 == result.grid.y_max % 60 == 0
    bounds = array_bounds(*scene["msi"].shape[1:], Affine(*scene["msi_transform"]))
    assert result.grid.x_min <= bounds[0]
    assert result.grid.y_max >= bounds[3]
    assert result.grid.x_min + result.grid.width * 60 >= bounds[2]
    assert result.grid.y_max - result.grid.height * 60 <= bounds[1]
    assert result.reference.dtype == result.moving.dtype == np.float32
    assert result.band == "B08"
    assert result.hsi_bands_used == [0, 2]
    valid = np.isfinite(result.reference) & np.isfinite(result.moving)
    assert np.corrcoef(result.reference[valid], result.moving[valid])[0, 1] > 0.995
    np.testing.assert_allclose(result.reference[valid], result.moving[valid], atol=0.004)
    assert result.clear_fraction == float(valid.mean())
    np.testing.assert_array_equal(scene["msi"], msi_before)
    np.testing.assert_array_equal(scene["hsi"], hsi_before)


def test_cloud_mask_and_nan_aware_average():
    # Same source/target centres make the before-warp cloud mask directly observable.
    hsi = np.full((3, 6, 6), 0.4, dtype="float32")
    hsi[0, 0, 0] = np.nan
    hsi[1] = 99  # Bad band must never contribute to the FWHM mean.
    hsi[2, 0, 0] = 0.6
    quality = np.zeros((6, 6), dtype="float32")
    quality[2:4, 2:4] = 0.9
    quality[4, 4] = 0.5  # Threshold is strictly greater than, not greater/equal.
    quality[5, 5] = np.nan
    msi = np.full((36, 36), 0.4, dtype="float32")
    msi[:6, :6] = np.nan
    result = build_common_grids(
        msi, (10, 0, 499_980, 0, -10, 3_620_040), "EPSG:32629",
        hsi, (60, 0, 499_980, 0, -60, 3_620_040), "EPSG:32629",
        np.array([800, 820, 850]), np.array([True, False, True]),
        hsi_quality=quality,
    )
    assert np.isnan(result.moving[2:4, 2:4]).all()
    assert np.isnan(result.moving[5, 5])
    assert result.moving[4, 4] == pytest.approx(0.4)
    assert result.moving[0, 0] == pytest.approx(0.6)
    assert np.isnan(result.reference[0, 0])
    assert result.hsi_bands_used == [0, 2]
    assert result.clear_fraction == pytest.approx(30 / 36)
    assert np.isnan(hsi[0, 0, 0])
    assert np.isfinite(hsi[:, 2:4, 2:4]).all()


@pytest.mark.parametrize("dy,dx", [(0, 0), (0.75, -0.5), (-0.4, 0.65)])
def test_fusion_identity_and_explicit_shift_sign(scene, tmp_path, dy, dx):
    result = fuse_to_cog(tmp_path / "fused.tif", **scene, model=translation(dy, dx))
    x, y = centers(Affine(*scene["msi_transform"]), scene["msi"].shape[1:])
    # Independent ground truth: positive dx samples east; positive dy samples south.
    expected = field(x + dx * 60, y - dy * 60)
    with rasterio.open(result.path) as src:
        actual = src.read(3).astype(float) / 10_000
        assert np.all(src.read(3) != -9999)
        np.testing.assert_allclose(actual, expected, atol=0.0004)
        if dy != 0:
            wrong_sign = field(x - dx * 60, y + dy * 60)
            assert np.mean(np.abs(actual - expected)) < 0.1 * np.mean(abs(actual - wrong_sign))


def test_cog_metadata_band_order_and_progress(scene, tmp_path):
    notifications = []
    result = fuse_to_cog(
        tmp_path / "fused.tif", **scene, model=translation(),
        progress=lambda *args: notifications.append(args),
    )
    metadata = json.loads(result.bands_json_path.read_text(encoding="utf-8"))
    assert result.band_count == 5
    assert result.msi_band_count == 2
    assert result.hsi_band_count == 3
    assert result.width == result.height == 240
    assert result.crs == "EPSG:32629"
    assert result.size_bytes == result.path.stat().st_size > 0
    assert result.bands_json_path.name == "fused_bands.json"
    assert metadata["crs"] == result.crs
    assert metadata["transform"] == list(scene["msi_transform"])
    assert metadata["width"] == metadata["height"] == 240
    assert metadata["scale"] == 10_000
    assert metadata["nodata"] == -9999
    assert [b["index"] for b in metadata["bands"]] == [1, 2, 3, 4, 5]
    assert [b["source"] for b in metadata["bands"]] == ["Sentinel-2"] * 2 + ["HSI"] * 3
    assert [b["wavelength_nm"] for b in metadata["bands"]] == [832.9, 664.9, 800, 850, 2200]
    assert [b["fwhm_nm"] for b in metadata["bands"]] == [None, None, 8, 9, 10]
    with rasterio.open(result.path) as src:
        assert src.dtypes == ("int16",) * 5
        assert src.nodata == -9999
        assert src.block_shapes == [(512, 512)] * 5
        assert src.overviews(1) == [2, 4, 8, 16]
        assert src.compression.value == "DEFLATE"
        assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert src.tags(ns="IMAGE_STRUCTURE")["INTERLEAVE"] == "PIXEL"
        assert src.tags(ns="IMAGE_STRUCTURE")["PREDICTOR"] == "2"
        assert src.descriptions == tuple(b["name"] for b in metadata["bands"])
        assert src.scales == (0.0001,) * 5
        assert tuple(src.transform)[:6] == scene["msi_transform"]
        np.testing.assert_array_equal(
            src.read([1, 2]), np.rint(scene["msi"].astype("float64") * 10_000),
        )
        np.testing.assert_allclose(src.read(4) - src.read(3), 800, atol=1)
        np.testing.assert_allclose(src.read(5), 0.5 * src.read(3) + 400, atol=1)
    fractions = [entry[0] for entry in notifications]
    assert fractions[0] == 0 and fractions[-1] == 1
    assert all(0 <= value <= 1 for value in fractions)
    assert fractions == sorted(fractions)
    assert {entry[1] for entry in notifications} == {"fusion", "cog"}
    assert notifications[-1][2] == "Fusion bilinéaire · bloc 2/2"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["fused.tif", "fused_bands.json"]


def test_affine_block_sizes_identical_and_native_sampling_bounded(scene, tmp_path, monkeypatch):
    model = ShiftModel("affine", np.array([0.25, -0.4, 0.2]), np.array([-0.4, 0.8, -0.3]))
    sampled_shapes, evaluated = [], []
    native_sampler = scipy.ndimage.map_coordinates
    native_evaluate = model.evaluate

    def sample(image, coordinates, **kwargs):
        # Only native HSI bands are sampled (single interpolation, no pre-resampling).
        assert any(np.array_equal(image, np.asarray(band, "float32"), equal_nan=True)
                   for band in scene["hsi"])
        assert kwargs["order"] == 1
        sampled_shapes.append(coordinates.shape)
        return native_sampler(image, coordinates, **kwargs)

    def evaluate(rows, cols):
        evaluated.append((rows.copy(), cols.copy()))
        return native_evaluate(rows, cols)

    monkeypatch.setenv("WEBSIG_USE_GPU", "0")   # the spy targets the SciPy (CPU) sampler
    monkeypatch.setattr(scipy.ndimage, "map_coordinates", sample)
    monkeypatch.setattr(model, "evaluate", evaluate)
    small = fuse_to_cog(tmp_path / "small.tif", **scene, model=model, rows_per_block=7)
    assert all(shape[0] == 2 and shape[1] <= 7 and shape[2] == 240 for shape in sampled_shapes)
    assert len(sampled_shapes) == 35 * 3  # One call per native good band per block.
    x, y = centers(Affine(*scene["msi_transform"]), scene["msi"].shape[1:])
    row60 = (scene["grid60"].y_max - y) / 60 - 0.5
    col60 = (x - scene["grid60"].x_min) / 60 - 0.5
    np.testing.assert_allclose(np.concatenate([r for r, _ in evaluated]), row60)
    np.testing.assert_allclose(np.concatenate([c for _, c in evaluated]), col60)
    large = fuse_to_cog(tmp_path / "large.tif", **scene, model=model, rows_per_block=300)
    with rasterio.open(small.path) as a, rasterio.open(large.path) as b:
        np.testing.assert_array_equal(a.read(), b.read())
        dy = 0.25 - 0.4 * col60 / 100 + 0.2 * row60 / 100
        dx = -0.4 + 0.8 * col60 / 100 - 0.3 * row60 / 100
        np.testing.assert_allclose(a.read(3) / 10_000, field(x + dx * 60, y - dy * 60), atol=0.0004)


def test_scaling_nan_outside_footprint_and_no_input_mutation(scene, tmp_path):
    msi = scene["msi"].copy()
    msi[0, 0, :4] = [np.nan, np.inf, -100, 100]
    hsi = scene["hsi"].copy()
    hsi[0, 20:25, 20:25] = np.nan
    hsi[2, 30:35, 30:35] = 100
    msi_before, hsi_before = msi.copy(), hsi.copy()
    arguments = {**scene, "msi": msi, "hsi": hsi, "hsi_fwhm_nm": None}
    result = fuse_to_cog(tmp_path / "nodata.tif", **arguments, model=translation())
    with rasterio.open(result.path) as src:
        np.testing.assert_array_equal(src.read(1)[0, :4], [-9999, -9999, -32768, 32767])
        assert np.any(src.read(3) == -9999)
        assert np.any(src.read(4) == 32767)
    metadata = json.loads(result.bands_json_path.read_text())
    assert all(b["fwhm_nm"] is None for b in metadata["bands"])
    outside = fuse_to_cog(tmp_path / "outside.tif", **scene, model=translation(100, 100))
    with rasterio.open(outside.path) as src:
        assert np.all(src.read([3, 4, 5]) == -9999)
    np.testing.assert_array_equal(msi, msi_before)
    np.testing.assert_array_equal(hsi, hsi_before)


@pytest.mark.parametrize("changes,match", [
    ({"rows_per_block": 0}, "rows_per_block"),
    ({"scale": 0}, "scale"),
    ({"nodata": -40000}, "nodata"),
    ({"msi_band_names": ["B08"]}, "MSI names"),
    ({"hsi_good": np.array([True])}, "good flags"),
    ({"hsi_fwhm_nm": np.array([1.0])}, "hsi_fwhm_nm"),
    ({"msi_crs": "EPSG:4326"}, "projected in metres"),
    ({"hsi_transform": (1, 1, 0, 0, -1, 0)}, "north-up"),
])
def test_invalid_fusion_inputs(scene, tmp_path, changes, match):
    with pytest.raises(ValueError, match=match):
        fuse_to_cog(tmp_path / "invalid.tif", **{**scene, **changes}, model=translation())
    assert not list(tmp_path.iterdir())


def test_existing_outputs_not_overwritten(scene, tmp_path):
    path = tmp_path / "existing.tif"
    path.write_bytes(b"keep existing input")
    with pytest.raises(FileExistsError):
        fuse_to_cog(path, **scene, model=translation())
    assert path.read_bytes() == b"keep existing input"


def test_older_gdal_uses_default_pixel_interleave(scene, tmp_path, monkeypatch):
    original_copy = fusion.copy_raster
    options_used = {}

    def copy(source, destination, **options):
        options_used.update(options)
        return original_copy(source, destination, **options)

    monkeypatch.setattr(rasterio, "__gdal_version__", "3.10.3")
    monkeypatch.setattr(fusion, "copy_raster", copy)
    result = fuse_to_cog(tmp_path / "older.tif", **scene, model=translation())
    assert options_used["driver"] == "COG"
    assert "INTERLEAVE" not in options_used
    with rasterio.open(result.path) as src:
        assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert src.tags(ns="IMAGE_STRUCTURE")["INTERLEAVE"] == "PIXEL"


def test_common_grid_custom_bounds_and_invalid_inputs(scene):
    result = common(scene, bounds=(500_101, 3_618_201, 501_201, 3_619_501))
    assert result.grid == common_grid_from_bounds(
        (500_101, 3_618_201, 501_201, 3_619_501), "EPSG:32629",
    )
    with pytest.raises(ValueError, match="unsupported"):
        common(scene, band="B99")
    with pytest.raises(ValueError, match="hsi_quality"):
        common(scene, hsi_quality=np.zeros((1, 1)))
    with pytest.raises(ValueError, match="max_cloud_probability"):
        common(scene, max_cloud_probability=2)
    with pytest.raises(ValueError, match="no good bands"):
        common({**scene, "hsi_good": np.zeros(4, dtype=bool)})


def test_rgb_preview_is_a_small_uint8_cog(tmp_path):
    from geocore.m3_coregistration.preview import write_rgb_preview

    rng = np.random.default_rng(1)
    msi = rng.uniform(0.05, 0.4, size=(3, 300, 260)).astype("float32")
    msi[:, :10, :10] = np.nan
    path = write_rgb_preview(tmp_path / "p.tif", msi, ["B02", "B03", "B04"],
                             (10.0, 0.0, 700_000.0, 0.0, -10.0, 3_630_000.0), "EPSG:32629")
    with rasterio.open(path) as src:
        assert src.count == 3 and src.dtypes == ("uint8",) * 3 and src.nodata == 0
        assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG" and src.overviews(1)
        data = src.read()
        assert (data[:, :10, :10] == 0).all() and (data[:, 20:, 20:] > 0).all()
        # band 1 of the preview is B04 (red), i.e. input index 2
        assert np.corrcoef(data[0, 20:, 20:].ravel(), msi[2, 20:, 20:].ravel())[0, 1] > 0.99
    with pytest.raises(ValueError, match="B02"):
        write_rgb_preview(tmp_path / "x.tif", msi[:2], ["B03", "B04"],
                          (10, 0, 0, 0, -10, 0), "EPSG:32629")
