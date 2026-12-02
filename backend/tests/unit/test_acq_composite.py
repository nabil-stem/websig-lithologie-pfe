"""composite_s2: SCL cloud masking, per-pixel median / mean and the date bitmask."""

import numpy as np
import pytest
import rasterio
from rasterio.transform import Affine
from rasterio.warp import transform_bounds

from geocore.acquisition.composite import SCL_REJECTED, composite_s2, group_by_date
from geocore.acquisition.stac_s2 import S2Item
from geocore.m3_coregistration import S2_BANDS

X0, Y0, SIZE = 300000.0, 3700240.0, 240.0          # one 240 m tile, UL multiple of 60 m
N10, N20 = int(SIZE / 10), int(SIZE / 20)


def _write(path, res, data):
    profile = {"driver": "GTiff", "height": data.shape[0], "width": data.shape[1], "count": 1,
               "dtype": data.dtype.name, "crs": "EPSG:32629", "nodata": 0,
               "transform": Affine(res, 0, X0, 0, -res, Y0)}
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data, 1)


@pytest.fixture()
def dates(tmp_path):
    """Three passes: B04 = 1000 / 2000 / 3000 DN, B11 = 4000 / 5000 / 6000 DN.

    SCL (20 m): date 1 cloudy (9) in the NW quarter, date 3 shadowed (3) in the SE quarter,
    and all three dates rejected (8, 10, 11) in the NE quarter.
    """
    paths, items = {}, []
    half = N20 // 2
    for index, day in enumerate(["2023-11-17", "2023-11-22", "2023-11-27"]):
        scl = np.full((N20, N20), 4 if index != 1 else 5, np.uint8)
        if index == 0:
            scl[:half, :half] = 9
        if index == 2:
            scl[half:, half:] = 3
        scl[:half, half:] = (8, 10, 11)[index]
        layers = {"B04": (10, np.full((N10, N10), 1000 * (index + 1), np.uint16)),
                  "B11": (20, np.full((N20, N20), 4000 + 1000 * index, np.uint16)),
                  "SCL": (20, scl)}
        assets = {}
        for band, (res, data) in layers.items():
            href = f"https://cogs.example/{day}_{band}.tif"
            paths[href] = tmp_path / f"{day}_{band}.tif"
            _write(paths[href], res, data)
            assets[band] = href
        items.append(S2Item(
            id=f"S2A_29SNR_{day.replace('-', '')}_0_L2A", datetime=f"{day}T11:13:40Z",
            cloud_cover=10.0, footprint={}, coverage_pct=100.0, epsg=32629, mgrs="29SNR",
            boa_offset_applied=True, processing_baseline="05.09", assets=assets))
    return items, lambda href: rasterio.open(paths[href])


BOUNDS = transform_bounds("EPSG:32629", "EPSG:4326", X0 + 20, Y0 - SIZE + 20, X0 + SIZE - 20,
                          Y0 - 20)


def _quarters(array):
    """Values at the centre of the NW, NE, SW and SE quarters of the tile."""
    rows, cols = array.shape[-2:]
    picks = [(rows // 4, cols // 4), (rows // 4, 3 * cols // 4),
             (3 * rows // 4, cols // 4), (3 * rows // 4, 3 * cols // 4)]
    return [array[..., r, c] for r, c in picks]


def test_median_masks_clouds_shadows_and_records_dates(dates):
    items, opener = dates
    events = []
    result = composite_s2(list(reversed(items)), BOUNDS, bands=["B04", "B11"], opener=opener,
                          progress=lambda f, s, m: events.append(f))
    assert result.dates == ["2023-11-17", "2023-11-22", "2023-11-27"]
    stack = result.stack
    assert stack.band_names == ["B04", "B11"] and stack.quality.dtype == np.uint16
    nw, ne, sw, se = _quarters(stack.data)
    np.testing.assert_allclose(nw, [0.25, 0.55])        # date 1 cloudy → median of 2 and 3
    assert np.isnan(ne).all()                            # never clear → nodata
    np.testing.assert_allclose(sw, [0.20, 0.50])        # all three clear
    np.testing.assert_allclose(se, [0.15, 0.45])        # date 3 shadowed → median of 1 and 2
    assert [int(q) for q in _quarters(stack.quality)] == [0b110, 0, 0b111, 0b011]
    assert result.covered_fraction == pytest.approx(0.75, abs=0.05)
    assert result.clear_fraction[1] == pytest.approx(0.75, abs=0.05)
    assert events[-1] == 1.0 and events == sorted(events)
    assert list(stack.wavelengths_nm) == [S2_BANDS[b][0] for b in stack.band_names]


def test_mean_and_validation(dates):
    items, opener = dates
    result = composite_s2(items, BOUNDS, method="mean", bands=["B04"], opener=opener)
    np.testing.assert_allclose(_quarters(result.stack.data[0]), [0.25, np.nan, 0.2, 0.15])
    with pytest.raises(ValueError):
        composite_s2(items, BOUNDS, method="max", opener=opener)
    with pytest.raises(ValueError):
        composite_s2([], BOUNDS, opener=opener)


def test_group_by_date_and_rejected_classes():
    assert {0, 3, 8, 9, 10, 11} <= set(SCL_REJECTED) and not {4, 5, 6} & set(SCL_REJECTED)
    item = S2Item(id="b", datetime="2023-11-27T11:13:55Z", cloud_cover=None, footprint={},
                  coverage_pct=50.0, epsg=32629, mgrs="29SPR", boa_offset_applied=True,
                  processing_baseline=None, assets={})
    other = S2Item(**{**item.__dict__, "id": "a", "datetime": "2023-11-27T11:13:40Z"})
    assert [i.id for i in group_by_date([item, other])["2023-11-27"]] == ["a", "b"]


def test_band_groups_follow_the_memory_budget_without_changing_the_result(dates):
    items, opener = dates
    reads = []

    def counting(href):
        reads.append(href)
        return opener(href)

    whole = composite_s2(items, BOUNDS, bands=["B04", "B11", "B12"], opener=counting)
    assert all("B12" not in href for href in reads)      # B12 absent from the tiles: skipped
    tiny = composite_s2(items, BOUNDS, bands=["B04", "B11"], opener=opener,
                        memory_budget_mb=1e-6)          # one band per round
    np.testing.assert_array_equal(tiny.stack.data, whole.stack.data[:2])
    np.testing.assert_array_equal(tiny.stack.quality, whole.stack.quality)
    assert np.isnan(whole.stack.data[2]).all()
