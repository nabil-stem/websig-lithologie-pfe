"""Prepared-scene round trips, schema compatibility and windowed reads."""

import hashlib
import json

import numpy as np
import pytest
import rasterio
from rasterio.transform import Affine, xy
from rasterio.warp import transform_bounds

from app.schemas.scene import SceneProduct
from geocore.io import RasterStack, read_scene, write_scene


@pytest.fixture
def stack():
    data = np.arange(3 * 4 * 6, dtype=np.float32).reshape(3, 4, 6) / 100
    data[0, 1, 2] = np.nan
    data[1] = np.nan
    return RasterStack(
        data=data, transform=(10, 0, 500000, 0, -10, 3600000), crs="EPSG:32629",
        band_names=["red", "gap", "nir"], wavelengths_nm=np.array([665, 1400, 833]),
        fwhm_nm=np.array([31, 8, 106]), good=np.array([True, False, True]),
        quality=np.array([[4, 5, 6, 7, 8, 9]] * 4, dtype=np.uint8),
    )


def save(tmp_path, stack):
    return write_scene(
        tmp_path / "interim", "test_scene", stack, sensor="EMIT", kind="hsi",
        acquired_at="2022-08-19T14:02:14Z",
        roi_geojson={"type": "Polygon", "coordinates": []}, data_dir=tmp_path,
    )


def test_scene_round_trip(tmp_path, stack):
    manifest_path = save(tmp_path, stack)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    validated = SceneProduct.model_validate(manifest)
    assert set(manifest) == set(SceneProduct.model_fields)
    assert validated.raster_path == "interim/test_scene/reflectance.tif"
    assert validated.quality_mask_path == "interim/test_scene/quality.tif"
    with (manifest_path.parent / "reflectance.tif").open("rb") as stream:
        assert validated.checksum_sha256 == hashlib.file_digest(stream, "sha256").hexdigest()
    with rasterio.open(tmp_path / validated.raster_path) as src:
        assert src.dtypes == ("float32",) * 3
        assert src.nodata == -9999
        assert src.block_shapes == [(256, 256)] * 3
        assert src.compression.value == "DEFLATE"
        assert src.tags(ns="IMAGE_STRUCTURE")["PREDICTOR"] == "3"
        assert src.descriptions == tuple(stack.band_names)
    result = read_scene(manifest, tmp_path)
    np.testing.assert_array_equal(result.data, stack.data)
    np.testing.assert_array_equal(result.quality, stack.quality)
    np.testing.assert_array_equal(result.good, stack.good)
    np.testing.assert_array_equal(result.wavelengths_nm, stack.wavelengths_nm)
    np.testing.assert_array_equal(result.fwhm_nm, stack.fwhm_nm)
    assert result.data.dtype == np.float32
    assert result.band_names == stack.band_names
    assert result.transform == stack.transform
    assert result.crs == stack.crs


@pytest.mark.parametrize("bounds_crs", [None, "EPSG:4326"])
def test_scene_window_covers_bounds(tmp_path, stack, bounds_crs):
    manifest = json.loads(save(tmp_path, stack).read_text(encoding="utf-8"))
    bounds = (500011, 3599971, 500029, 3599989)
    if bounds_crs:
        bounds = transform_bounds(stack.crs, bounds_crs, *bounds)
    result = read_scene(manifest, tmp_path, bounds=bounds, bounds_crs=bounds_crs)
    np.testing.assert_array_equal(result.data, stack.data[:, 1:3, 1:3])
    np.testing.assert_array_equal(result.quality, stack.quality[1:3, 1:3])
    assert result.transform == (10, 0, 500010, 0, -10, 3599990)
    assert xy(Affine(*result.transform), 0, 0) == (500015, 3599985)


def test_scene_float_quality_and_optional_metadata(tmp_path, stack):
    stack.quality = np.arange(24, dtype=np.float32).reshape(4, 6) / 100
    stack.quality[0, 0] = np.nan
    stack.fwhm_nm = None
    manifest = json.loads(save(tmp_path, stack).read_text(encoding="utf-8"))
    result = read_scene(manifest, tmp_path)
    np.testing.assert_array_equal(result.quality, stack.quality)
    assert result.quality.dtype == np.float32
    assert result.fwhm_nm is None


def test_scene_without_quality_and_scaled_reordered_bands(tmp_path, stack):
    stack.quality = None
    manifest = json.loads(save(tmp_path, stack).read_text(encoding="utf-8"))
    assert manifest["quality_mask_path"] is None
    manifest["reflectance_scale"] = 0.5
    manifest["bands"] = list(reversed(manifest["bands"]))
    result = read_scene(manifest, tmp_path)
    np.testing.assert_array_equal(result.data, stack.data[::-1] * np.float32(0.5))
    assert result.band_names == list(reversed(stack.band_names))
    assert result.quality is None


def test_scene_bounds_clipped_and_disjoint_rejected(tmp_path, stack):
    manifest = json.loads(save(tmp_path, stack).read_text(encoding="utf-8"))
    result = read_scene(manifest, tmp_path, bounds=(499990, 3599990, 500010, 3600010))
    np.testing.assert_array_equal(result.data, stack.data[:, :1, :1])
    with pytest.raises(ValueError, match="do not overlap"):
        read_scene(manifest, tmp_path, bounds=(0, 0, 10, 10))


def test_scene_refuses_overwrite_and_paths_outside_data_dir(tmp_path, stack):
    path = save(tmp_path, stack)
    with pytest.raises(FileExistsError):
        save(tmp_path, stack)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["raster_path"] = "../outside.tif"
    with pytest.raises(ValueError, match="relative"):
        read_scene(manifest, tmp_path)
