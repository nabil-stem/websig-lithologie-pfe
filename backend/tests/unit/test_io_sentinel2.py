"""Tiny overlapping SAFE tiles are GeoTIFFs deliberately named *.jp2."""

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from geocore.io import (
    S2_FUSION_BANDS,
    S2_NATIVE_RES,
    find_band_files,
    read_boa_offsets,
    read_s2_l2a,
)
from geocore.m3_coregistration import S2_BANDS


@pytest.fixture
def safe_tree(tmp_path):
    for tile, x_min in [("A", 500000), ("B", 500020)]:
        safe = tmp_path / f"{tile}.SAFE" / f"{tile}.SAFE"
        safe.mkdir(parents=True)
        (safe / "MTD_MSIL2A.xml").write_text(
            '<n:root xmlns:n="urn:s2"><n:BOA_ADD_OFFSET band_id="1">-1000</n:BOA_ADD_OFFSET>'
            '<n:BOA_ADD_OFFSET band_id="2">-1000</n:BOA_ADD_OFFSET>'
            '<n:BOA_QUANTIFICATION_VALUE>10000</n:BOA_QUANTIFICATION_VALUE></n:root>',
            encoding="utf-8",
        )
        ten = np.arange(16, dtype=np.uint16).reshape(4, 4) * 100 + 1100
        ten[0] = 0
        if tile == "B":
            ten[:] = 2100
        twenty = np.array([[2000, 3000], [4000, 5000]], dtype=np.uint16)
        quality = np.array([[4, 5], [6, 7]], dtype=np.uint8)
        if tile == "B":
            twenty += 4000
            quality += 4
        for band, resolution, values in [
            ("B04", 10, ten), ("B11", 20, twenty), ("SCL", 20, quality),
        ]:
            folder = safe / "GRANULE" / f"L2A_{tile}" / "IMG_DATA" / f"R{resolution}m"
            folder.mkdir(parents=True, exist_ok=True)
            with rasterio.open(
                folder / f"T29S{tile}_20220819T110619_{band}_{resolution}m.jp2",
                "w", driver="GTiff", height=values.shape[0], width=values.shape[1],
                count=1, dtype=values.dtype, crs="EPSG:32629", nodata=0,
                transform=from_origin(x_min, 3600000, resolution, resolution),
            ) as dst:
                dst.write(values, 1)
    return tmp_path


def test_find_tiles_and_calibration(safe_tree, tmp_path):
    assert len(find_band_files(safe_tree, "B04")) == 2
    assert len(find_band_files(safe_tree, "B11", 20)) == 2
    assert find_band_files(safe_tree, "B04", 20) == []
    assert read_boa_offsets(safe_tree) == (-1000, 10000)
    assert read_boa_offsets(tmp_path / "absent") == (-1000, 10000)
    assert S2_NATIVE_RES == {**{name: band[2] for name, band in S2_BANDS.items()}, "SCL": 20}
    assert S2_FUSION_BANDS == [
        "B02", "B03", "B04", "B08", "B05", "B06", "B07", "B8A", "B11", "B12",
    ]


def test_s2_union_overlap_offsets_and_nearest(safe_tree):
    stack = read_s2_l2a(safe_tree, (500001, 3599961, 500059, 3599999), bands=["B04", "B11"])
    assert stack.data.shape == (2, 4, 6)
    assert stack.transform == (10, 0, 500000, 0, -10, 3600000)
    assert stack.crs == "EPSG:32629"
    assert stack.data.dtype == np.float32
    assert stack.quality.dtype == np.uint8
    assert np.isnan(stack.data[0, 0, :2]).all()
    np.testing.assert_allclose(stack.data[0, 0, 2:], 0.11)  # Second tile fills first's zeros.
    np.testing.assert_allclose(stack.data[0, 1], [0.05, 0.06, 0.07, 0.08, 0.11, 0.11])
    coarse = np.array([[0.1, 0.2, 0.6], [0.3, 0.4, 0.8]], dtype=np.float32)
    np.testing.assert_array_equal(stack.data[1], coarse.repeat(2, axis=0).repeat(2, axis=1))
    np.testing.assert_array_equal(
        stack.quality, np.array([[4, 5, 9], [6, 7, 11]]).repeat(2, axis=0).repeat(2, axis=1),
    )
    np.testing.assert_array_equal(stack.wavelengths_nm, [S2_BANDS[b][0] for b in ["B04", "B11"]])
    np.testing.assert_array_equal(stack.good, [True, True])


def test_s2_uses_metadata_values(safe_tree):
    for path in safe_tree.rglob("MTD_MSIL2A.xml"):
        path.write_text(
            "<root><BOA_ADD_OFFSET>-200</BOA_ADD_OFFSET>"
            "<BOA_QUANTIFICATION_VALUE>2000</BOA_QUANTIFICATION_VALUE></root>",
            encoding="utf-8",
        )
    stack = read_s2_l2a(safe_tree, (500000, 3599960, 500060, 3600000), bands=["B11"])
    np.testing.assert_allclose(stack.data[0, 0], [0.9, 0.9, 1.4, 1.4, 3.4, 3.4])


def test_s2_reprojects_to_requested_crs(safe_tree):
    from rasterio.warp import transform_bounds

    bounds = transform_bounds("EPSG:32629", "EPSG:3857", 500000, 3599960, 500060, 3600000)
    stack = read_s2_l2a(safe_tree, bounds, crs="EPSG:3857", bands=["B11"])
    assert stack.crs == "EPSG:3857"
    assert np.isfinite(stack.data).any()
    assert set(np.unique(stack.quality)).issubset({0, 4, 5, 6, 7, 8, 9, 10, 11})


def test_s2_rejects_incompatible_metadata(safe_tree):
    next(safe_tree.rglob("MTD_MSIL2A.xml")).write_text(
        "<root><BOA_ADD_OFFSET>-2000</BOA_ADD_OFFSET></root>", encoding="utf-8",
    )
    with pytest.raises(ValueError, match="share scalar"):
        read_boa_offsets(safe_tree)


def test_s2_missing_band_and_invalid_grid(safe_tree):
    with pytest.raises(FileNotFoundError):
        read_s2_l2a(safe_tree, (500000, 3599960, 500060, 3600000), bands=["B02"])
    with pytest.raises(ValueError):
        read_s2_l2a(safe_tree, (500000, 3599960, 500060, 3600000), resolution_m=0)
