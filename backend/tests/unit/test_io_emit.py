"""Offline EMIT hyperslabs, including the native centre/corner convention."""

import numpy as np
import pytest
from netCDF4 import Dataset
from rasterio.transform import Affine, xy

from geocore.io import read_emit_l3


@pytest.fixture
def emit_file(tmp_path):
    path = tmp_path / "emit.nc"
    data = np.arange(3 * 6 * 7, dtype=np.float32).reshape(3, 6, 7) / 1000
    data[0, 2, 2] = -32768
    data[2, 3, 3] = -9999
    quality = np.arange(42, dtype=np.float32).reshape(6, 7) / 100
    with Dataset(path, "w") as ds:
        for name, size in [("bands", 3), ("lat", 6), ("lon", 7)]:
            ds.createDimension(name, size)
        ds.createVariable("lat", "f8", ("lat",))[:] = 33 - np.arange(6) * 0.1
        ds.createVariable("lon", "f8", ("lon",))[:] = -7 + np.arange(7) * 0.1
        ds.createVariable(
            "reflectance", "f4", ("bands", "lat", "lon"), fill_value=-32768,
        )[:] = data
        ds.time_coverage_start = "2022-08-19T14:02:14+0000"
        params = ds.createGroup("sensor_band_parameters")
        params.createVariable("wavelengths", "f4", ("bands",))[:] = [500, 1400, 2200]
        params.createVariable("fwhm", "f4", ("bands",))[:] = [7, 8, 9]
        params.createVariable("good_wavelengths", "u1", ("bands",))[:] = [1, 0, 1]
        masks = ds.createGroup("masks")
        masks.createVariable("cloud_probability", "f4", ("lat", "lon"))[:] = quality
    return path, data, quality


def test_emit_hyperslab_and_pixel_centres(emit_file, monkeypatch):
    from geocore.io import emit

    path, data, quality = emit_file
    reads = []

    class RecordingVariable:
        dimensions = ("bands", "lat", "lon")

        def __init__(self, variable):
            self.variable = variable

        def __getitem__(self, key):
            reads.append(key)
            return self.variable[key]

    class RecordingDataset:
        def __init__(self, *args):
            self.dataset = Dataset(*args)
            self.groups = self.dataset.groups

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.dataset.close()

        def __getitem__(self, key):
            variable = self.dataset[key]
            return RecordingVariable(variable) if key == "reflectance" else variable

    monkeypatch.setattr(emit, "Dataset", RecordingDataset)
    stack = read_emit_l3(path, (-6.89, 32.61, -6.61, 32.89), margin_deg=0.02)
    assert reads == [(slice(None), slice(1, 5), slice(1, 5))]
    expected = data[:, 1:5, 1:5].copy()
    expected[(expected == -32768) | (expected == -9999)] = np.nan
    expected[1] = np.nan
    np.testing.assert_array_equal(stack.data, expected)
    np.testing.assert_array_equal(stack.quality, quality[1:5, 1:5])
    assert stack.data.dtype == np.float32
    assert stack.crs == "EPSG:4326"
    assert stack.band_names == ["emit_b001", "emit_b002", "emit_b003"]
    np.testing.assert_array_equal(stack.good, [True, False, True])
    np.testing.assert_array_equal(stack.wavelengths_nm, [500, 1400, 2200])
    np.testing.assert_array_equal(stack.fwhm_nm, [7, 8, 9])
    transform = Affine(*stack.transform)
    np.testing.assert_allclose(xy(transform, [0, 3], [0, 3]), [[-6.9, -6.6], [32.9, 32.6]])


def test_emit_one_pixel_window(emit_file):
    stack = read_emit_l3(emit_file[0], (-6.905, 32.895, -6.895, 32.905), margin_deg=0)
    assert stack.data.shape == (3, 1, 1)
    np.testing.assert_allclose(xy(Affine(*stack.transform), 0, 0), (-6.9, 32.9))


@pytest.mark.parametrize("bbox, margin", [
    ((-1, 0, 1, 1), 0), ((-7, 32, -6, 33), -1), ((-6, 32, -7, 33), 0),
])
def test_emit_rejects_invalid_or_disjoint_bounds(emit_file, bbox, margin):
    with pytest.raises(ValueError):
        read_emit_l3(emit_file[0], bbox, margin)
