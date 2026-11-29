"""Earth Search STAC parsing (fake session) and windowed mosaics from local GeoTIFF tiles."""

import numpy as np
import pytest
import rasterio
from rasterio.errors import RasterioIOError
from rasterio.transform import Affine, rowcol
from rasterio.warp import transform_bounds

from geocore.acquisition import stac_s2
from geocore.acquisition.stac_s2 import S2Item, dn_offset, read_s2_window, search_s2

BBOX = (-7.0, 32.8, -6.8, 33.0)


def _feature(item_id, when, cloud, *, offset_applied=True, baseline="05.09", code=True):
    properties = {
        "datetime": when, "eo:cloud_cover": cloud, "mgrs:utm_zone": 29,
        "mgrs:latitude_band": "S", "mgrs:grid_square": "NR",
        "s2:processing_baseline": baseline, "earthsearch:boa_offset_applied": offset_applied,
    }
    properties["proj:code" if code else "proj:epsg"] = "EPSG:32629" if code else 32629
    keys = ["blue", "green", "red", "rededge1", "rededge2", "rededge3", "nir", "nir08",
            "swir16", "swir22", "scl", "visual", "red-jp2"]
    return {
        "type": "Feature", "id": item_id, "properties": properties,
        "geometry": {"type": "Polygon", "coordinates": [[
            [-7.0, 32.8], [-6.9, 32.8], [-6.9, 33.0], [-7.0, 33.0], [-7.0, 32.8]]]},
        "assets": {key: {"href": f"https://cogs.example/{item_id}/{key}.tif"} for key in keys},
    }


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        return None


class FakeSession:
    def __init__(self, pages):
        self.pages, self.calls = list(pages), []

    def post(self, url, json=None, timeout=None):
        self.calls.append(("POST", url, json))
        return FakeResponse(self.pages.pop(0))

    def get(self, url, timeout=None):
        self.calls.append(("GET", url, None))
        return FakeResponse(self.pages.pop(0))


def test_search_parses_items_and_follows_next_link():
    page1 = {
        "features": [_feature("S2A_29SNR_20231127_0_L2A", "2023-11-27T11:13:45.123Z", 3.5),
                     _feature("S2B_29SNR_20231122_0_L2A", "2023-11-22T11:13:45Z", 90)],
        "links": [{"rel": "next", "href": "https://earth-search.example/v1/search",
                   "method": "POST", "body": {"next": "abc"}}],
    }
    page2 = {"features": [_feature("S2A_29SNR_20231117_0_L2A", "2023-11-17T11:13:45Z", 1.0,
                                   offset_applied=None, baseline="04.00", code=False)],
             "links": []}
    session = FakeSession([page1, page2])
    items = search_s2(BBOX, "2023-11-01", "2023-11-30", max_cloud=50, session=session)
    assert [item.id for item in items] == ["S2A_29SNR_20231117_0_L2A", "S2A_29SNR_20231127_0_L2A"]
    first, second = items
    assert first.epsg == 32629 and second.epsg == 32629  # proj:epsg and proj:code
    assert second.mgrs == "29SNR" and second.cloud_cover == 3.5
    assert second.boa_offset_applied is True and second.processing_baseline == "05.09"
    assert first.boa_offset_applied is None
    assert set(second.assets) == {"B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A",
                                  "B11", "B12", "SCL"}
    assert second.assets["B8A"].endswith("/nir08.tif")
    assert second.coverage_pct == pytest.approx(50.0)
    method, url, body = session.calls[0]
    assert method == "POST" and url == stac_s2.STAC_SEARCH_URL
    assert body == {"collections": ["sentinel-2-l2a"], "bbox": list(BBOX),
                    "datetime": "2023-11-01T00:00:00Z/2023-11-30T23:59:59Z", "limit": 100}
    assert session.calls[1] == ("POST", "https://earth-search.example/v1/search",
                                {"next": "abc"})


def _item(name, applied, baseline, assets):
    return S2Item(id=name, datetime="2023-11-27T11:13:45Z", cloud_cover=0.0, footprint={},
                  coverage_pct=100.0, epsg=32629, mgrs="29SNR", boa_offset_applied=applied,
                  processing_baseline=baseline, assets=assets)


def test_offset_rules():
    assert dn_offset(_item("a", True, "05.09", {})) == 0.0
    assert dn_offset(_item("b", False, "05.09", {})) == 1000.0
    assert dn_offset(_item("c", None, "04.00", {})) == 1000.0
    assert dn_offset(_item("d", False, "03.01", {})) == 0.0
    assert dn_offset(_item("e", None, None, {})) == 0.0


# Two synthetic tiles in EPSG:32629 (UL corners multiples of 60 m, like real S2 tiles).
Y0 = 3700240.0
XA, XB = 300000.0, 300160.0
SIZE_M = 240.0


def _write(path, x0, res, data):
    profile = {"driver": "GTiff", "height": data.shape[0], "width": data.shape[1], "count": 1,
               "dtype": data.dtype.name, "crs": "EPSG:32629", "nodata": 0,
               "transform": Affine(res, 0, x0, 0, -res, Y0)}
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data, 1)


@pytest.fixture()
def tiles(tmp_path):
    n10, n20 = int(SIZE_M / 10), int(SIZE_M / 20)
    paths = {}
    # Tile A: B04 = 3000 except a nodata strip (last 2 columns, x >= 300220); B11 unique per px.
    red_a = np.full((n10, n10), 3000, np.uint16)
    red_a[:, -2:] = 0
    swir_a = (1000 + 100 * np.arange(n20)[:, None] + np.arange(n20)[None, :]).astype(np.uint16)
    scl_a = np.full((n20, n20), 4, np.uint8)
    # Tile B: B04 = 5000 (baseline offset rule), B11 = 7000, SCL = 8.
    red_b = np.full((n10, n10), 5000, np.uint16)
    swir_b = np.full((n20, n20), 7000, np.uint16)
    scl_b = np.full((n20, n20), 8, np.uint8)
    for name, x0, res, data in [("A_B04", XA, 10, red_a), ("A_B11", XA, 20, swir_a),
                                ("A_SCL", XA, 20, scl_a), ("B_B04", XB, 10, red_b),
                                ("B_B11", XB, 20, swir_b), ("B_SCL", XB, 20, scl_b)]:
        paths[f"https://cogs.example/{name}.tif"] = tmp_path / f"{name}.tif"
        _write(paths[f"https://cogs.example/{name}.tif"], x0, res, data)
    item_a = _item("S2A_29SNR_A", True, "05.09", {
        "B04": "https://cogs.example/A_B04.tif", "B11": "https://cogs.example/A_B11.tif",
        "SCL": "https://cogs.example/A_SCL.tif"})
    item_b = _item("S2A_29SNR_B", False, "05.09", {
        "B04": "https://cogs.example/B_B04.tif", "B11": "https://cogs.example/B_B11.tif",
        "SCL": "https://cogs.example/B_SCL.tif"})
    opened = []

    def opener(href):
        opened.append(href)
        return rasterio.open(paths[href])

    return item_a, item_b, opener, opened


def _centres(stack):
    a, b, c, d, e, f = stack.transform  # rasterio Affine order
    rows, cols = np.mgrid[0:stack.data.shape[1], 0:stack.data.shape[2]] + 0.5
    return a * cols + b * rows + c, d * cols + e * rows + f


def test_read_window_mosaic_offsets_nearest_scl_and_grid(tiles):
    item_a, item_b, opener, opened = tiles
    inner = (300050.0, 3699950.0, 300350.0, 3700190.0)  # extends 50 m south of the tiles
    bounds_wgs84 = transform_bounds("EPSG:32629", "EPSG:4326", *inner)
    events = []
    stack = read_s2_window([item_a, item_b], bounds_wgs84, bands=["B04", "B11"],
                           opener=opener, progress=lambda f, s, m: events.append((f, s, m)))
    a, b, c, d, e, f = stack.transform
    assert (a, b, d, e) == (10.0, 0.0, 0.0, -10.0)
    assert c % 10 == 0 and f % 10 == 0  # snapped outward to the 10 m lattice
    height, width = stack.data.shape[1:]
    assert c <= inner[0] and c + width * 10 >= inner[2]
    assert f >= inner[3] and f - height * 10 <= inner[1]
    assert stack.crs == "EPSG:32629" and stack.band_names == ["B04", "B11"]
    assert stack.wavelengths_nm[0] == pytest.approx(664.9) and stack.good.all()
    assert stack.quality.dtype == np.uint8 and stack.data.dtype == np.float32
    assert set(opened) == {f"https://cogs.example/{n}.tif"
                           for n in ("A_B04", "A_B11", "A_SCL", "B_B04", "B_B11", "B_SCL")}
    # Reads run in parallel (3 steps × 2 tiles = 6 window reads): progress counts completed reads.
    reads = [m for _, _, m in events if "/" in m and not m.startswith("6/")][:6]
    assert [m.split()[1] for m in reads] == [f"{i}/6" for i in range(1, 7)]
    assert {m.split()[0] for m in reads} == {"B04", "B11", "SCL"}
    fractions = [f for f, _, _ in events]
    assert fractions == sorted(fractions) and fractions[-1] == 1.0
    assert events[-1][0] == 1.0 and all(s == "sentinel2" for _, s, _ in events)

    xs, ys = _centres(stack)
    inside_y = (ys > Y0 - SIZE_M) & (ys < Y0)
    in_a = inside_y & (xs > XA) & (xs < XA + SIZE_M)
    in_b = inside_y & (xs > XB) & (xs < XB + SIZE_M)
    red, swir = stack.data
    # B04: tile A first (offset applied → DN/1e4); its nodata strip is filled by tile B
    # ((DN - 1000)/1e4, baseline ≥ 04.00); outside both tiles → NaN.
    a_valid = in_a & (xs < 300220)
    assert np.allclose(red[a_valid], 0.3)
    assert np.allclose(red[in_b & ~a_valid], 0.4)
    assert np.isnan(red[~in_a & ~in_b]).all() and (~in_a & ~in_b).any()
    # B11 (20 m) → 10 m nearest: every 10 m pixel carries its parent 20 m DN exactly.
    row20 = np.floor((Y0 - ys[in_a]) / 20).astype(int)
    col20 = np.floor((xs[in_a] - XA) / 20).astype(int)
    assert np.allclose(swir[in_a], (1000 + 100 * row20 + col20) / 1e4)
    assert np.allclose(swir[in_b & ~in_a], 0.6)
    # SCL: first valid value, 0 where no tile.
    assert (stack.quality[in_a] == 4).all() and (stack.quality[in_b & ~in_a] == 8).all()
    assert (stack.quality[~in_a & ~in_b] == 0).all()
    # Same pixel addressed by coordinates (rasterio rowcol on the output transform).
    row, col = rowcol(Affine(*stack.transform), 300235.0, 3700100.0)
    assert red[row, col] == pytest.approx(0.4) and stack.quality[row, col] == 4


def test_read_window_only_reads_needed_window(tiles):
    item_a, _, opener, _ = tiles
    inner = (300020.0, 3700100.0, 300060.0, 3700140.0)
    stack = read_s2_window([item_a], transform_bounds("EPSG:32629", "EPSG:4326", *inner),
                           bands=["B04"], opener=opener)
    assert stack.data.shape[1] < 10 and stack.data.shape[2] < 10
    assert np.allclose(stack.data[0], 0.3)


def test_read_window_retries_io_errors(tiles, monkeypatch):
    item_a, _, opener, _ = tiles
    monkeypatch.setattr(stac_s2, "RETRY_DELAY_S", 0.0)
    failures = {"count": 0}

    def flaky(href):
        if failures["count"] == 0:
            failures["count"] += 1
            raise RasterioIOError("simulated network error")
        return opener(href)

    inner = (300020.0, 3700100.0, 300060.0, 3700140.0)
    stack = read_s2_window([item_a], transform_bounds("EPSG:32629", "EPSG:4326", *inner),
                           bands=["B04"], opener=flaky, max_retries=1)
    assert failures["count"] == 1 and np.allclose(stack.data[0], 0.3)
    with pytest.raises(ValueError):
        read_s2_window([], BBOX)
    with pytest.raises(ValueError):
        read_s2_window([item_a], BBOX, bands=["B99"])
