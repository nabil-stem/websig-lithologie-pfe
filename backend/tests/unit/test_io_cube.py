import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import Affine

from geocore.io.cube import read_cube_window


def _cube(path, overviews):
    rng = np.random.default_rng(1)
    data = rng.integers(500, 5000, size=(4, 64, 64)).astype("int16")
    with rasterio.open(path, "w", driver="GTiff", width=64, height=64, count=4, dtype="int16",
                       nodata=-9999, crs="EPSG:32629", transform=Affine(10, 0, 1000, 0, -10, 2000),
                       tiled=True, blockxsize=32, blockysize=32, interleave="pixel") as dst:
        dst.write(data)
        if overviews:
            dst.build_overviews([2, 4], Resampling.average)
    meta = {"scale": 10_000, "bands": [{"index": i + 1, "name": f"b{i}", "source": "HSI",
                                        "wavelength_nm": 500.0 + i} for i in range(4)]}
    return data, meta


def test_decimated_read_uses_the_overview_and_keeps_georeferencing(tmp_path):
    for overviews in (True, False):
        path = tmp_path / f"cube_{overviews}.tif"
        data, meta = _cube(path, overviews)
        bounds = (1000 + 80, 2000 - 560, 1000 + 560, 2000 - 80)   # cols/rows 8..56 (48 px)
        win = read_cube_window(path, meta, bounds, [1, 2, 3, 4], max_pixels=48 * 48 // 4)
        assert win.overview_factor == 2 and win.data.shape == (4, 24, 24)
        assert win.transform[0] == 20 and win.transform[2] == 1080 and win.transform[5] == 1920
        expected = data[:, 8:56, 8:56].reshape(4, 24, 2, 24, 2).mean(axis=(2, 4)) / 10_000
        assert np.allclose(win.data, expected, atol=2e-4)
