"""End-to-end M3: synthetic prepared scenes → POST /coregistration → eager Celery → report + COG."""

import numpy as np
import pytest
from pyproj import Transformer
from scipy.ndimage import gaussian_filter

from geocore.io import RasterStack, write_scene
from geocore.m3_coregistration import S2_BANDS

RES60 = 60.0
X0, Y1 = 690_000.0, 3_640_000.0   # UTM 29N origin (upper-left), Khouribga area
SIZE60 = 300                      # 300 px × 60 m = 18 km → 3×3+ windows of 128 px
TRUE_SHIFT_PX = (0.4, -0.3)       # HSI displaced by (dy, dx) on the 60 m grid


def _field(seed=3):
    rng = np.random.default_rng(seed)
    big = gaussian_filter(rng.normal(size=(SIZE60 * 6 + 60, SIZE60 * 6 + 60)), 9)
    return (big - big.min()) / (big.max() - big.min()) * 0.4 + 0.1   # reflectance-like, 10 m


@pytest.fixture(scope="module")
def scenes(tmp_path_factory):
    from app.core.config import get_settings

    data_dir = get_settings().data_dir
    f10 = _field()
    n10 = SIZE60 * 6
    msi_band = f10[:n10, :n10].astype("float32")
    msi = RasterStack(
        data=np.stack([msi_band * 0.8, msi_band]),       # B04, B08
        transform=(10.0, 0.0, X0, 0.0, -10.0, Y1), crs="EPSG:32629",
        band_names=["B04", "B08"],
        wavelengths_nm=np.array([S2_BANDS["B04"][0], S2_BANDS["B08"][0]]), fwhm_nm=None,
        good=np.array([True, True]), quality=None,
    )

    # HSI on a lon/lat grid (~60 m): sample the same field, displaced by TRUE_SHIFT_PX.
    to_ll = Transformer.from_crs("EPSG:32629", "EPSG:4326", always_xy=True)
    to_utm = Transformer.from_crs("EPSG:4326", "EPSG:32629", always_xy=True)
    lon0, lat1 = to_ll.transform(X0 - 600, Y1 + 600)
    lon1, lat0 = to_ll.transform(X0 + n10 * 10 + 600, Y1 - n10 * 10 - 600)
    dlon, dlat = 0.00064, 0.00054
    lons = np.arange(lon0, lon1, dlon) + dlon / 2
    lats = np.arange(lat1, lat0, -dlat) - dlat / 2
    glon, glat = np.meshgrid(lons, lats)
    x, y = to_utm.transform(glon, glat)
    dy, dx = TRUE_SHIFT_PX   # moving(p + d) == reference(p) → moving(q) = reference(q − d)
    col10 = (x - X0) / 10 - 0.5 - dx * 6   # f10[i] has its centre at X0 + (i + 0.5) * 10
    row10 = (Y1 - y) / 10 - 0.5 - dy * 6
    from scipy.ndimage import map_coordinates

    base = map_coordinates(f10, [row10, col10], order=1, cval=np.nan)
    wl = np.array([500.0, 665.0, 833.0, 1400.0, 2200.0])
    good = np.array([True, True, True, False, True])
    cube = np.stack([base * k for k in (0.7, 0.8, 1.0, 0.1, 0.6)]).astype("float32")
    hsi = RasterStack(
        data=cube, transform=(dlon, 0.0, lon0, 0.0, -dlat, lat1), crs="EPSG:4326",
        band_names=[f"emit_b{i:03d}" for i in range(1, 6)], wavelengths_nm=wl,
        fwhm_nm=np.full(5, 8.0), good=good, quality=np.zeros(base.shape, "float32"),
    )
    roi = {"type": "Polygon", "coordinates": [[[lon0, lat0], [lon1, lat0], [lon1, lat1],
                                               [lon0, lat1], [lon0, lat0]]]}
    interim = data_dir / "interim"
    write_scene(interim, "synth_hsi", hsi, sensor="EMIT", kind="hsi",
                acquired_at="2022-08-19T14:02:14Z", roi_geojson=roi, data_dir=data_dir)
    write_scene(interim, "synth_msi", msi, sensor="SENTINEL2", kind="msi",
                acquired_at="2022-08-19T11:06:19Z", roi_geojson=roi, data_dir=data_dir)
    return "synth_hsi", "synth_msi"


def test_rejects_unknown_scene_and_wrong_kind(client, scenes):
    hsi, msi = scenes
    url = "/api/processing/coregistration"
    r = client.post(url, json={"hsi_scene_id": "nope", "msi_scene_id": msi})
    assert r.status_code == 404
    r = client.post(url, json={"hsi_scene_id": msi, "msi_scene_id": hsi})
    assert r.status_code == 422


def test_mhfu_rejects_a_scene_missing_model_bands(client, scenes):
    hsi, msi = scenes
    response = client.post("/api/processing/coregistration", json={
        "hsi_scene_id": hsi, "msi_scene_id": msi, "params": {"sharpening": "mhfu"},
    })
    assert response.status_code == 422
    assert "MHFU-former" in response.json()["detail"]
    assert "B11" in response.json()["detail"]


def test_full_coregistration_recovers_shift_and_exports(client, scenes):
    hsi, msi = scenes
    r = client.post("/api/processing/coregistration",
                    json={"hsi_scene_id": hsi, "msi_scene_id": msi, "params": {"window_px": 96}})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]

    st = client.get(f"/api/processing/jobs/{job_id}").json()
    assert st["state"] == "succeeded", st

    rep = client.get(f"/api/processing/coregistration/{job_id}/report").json()
    assert rep["model"]["kind"] == "translation"
    acc = rep["absolute_accuracy"]
    assert acc["indicative_m"] >= acc["s2_geolocation_ce95_m"] == 7.0
    assert rep["shift_at_center"]["dy_px"] == pytest.approx(TRUE_SHIFT_PX[0], abs=0.1)
    assert rep["shift_at_center"]["dx_px"] == pytest.approx(TRUE_SHIFT_PX[1], abs=0.1)
    assert rep["rmse"]["after_px"] < rep["rmse"]["before_px"]
    # Default ×2 binning of adjacent good bands: (500+665), 833, 2200 — bad 1400 nm excluded and
    # never averaged across.
    assert rep["fusion"]["hsi_band_count"] == 3
    assert rep["fusion"]["hsi_bin"] == 2
    assert rep["fusion"]["sharpening"]["method"] == "hybrid"
    # This scene has no B11/B12: its SWIR band stays bilinear (never sharpened by a VNIR band).
    assert rep["fusion"]["sharpening"]["swir_bands"] == 0
    assert rep["fusion"]["sharpening"]["unsharpened_bands"] == 1
    assert rep["fusion"]["msi_band_count"] == 2

    files = {f["name"] for f in client.get(f"/api/processing/files/{job_id}").json()}
    assert {"report.json", "fused_cube.tif", "windows.csv"} <= files
    head = client.get(f"/api/processing/files/{job_id}/fused_cube.tif",
                      headers={"Range": "bytes=0-99"})
    assert head.status_code == 206 and len(head.content) == 100
    assert client.get(f"/api/processing/files/{job_id}/job.json").status_code == 404

    # Spectral inspector on the fused cube: centre of the scene, then outside.
    from pyproj import Transformer as _T
    lon, lat = _T.from_crs("EPSG:32629", "EPSG:4326", always_xy=True).transform(
        X0 + SIZE60 * 30, Y1 - SIZE60 * 30)
    sp = client.get("/api/processing/spectrum", params={"cube": job_id, "lon": lon, "lat": lat})
    assert sp.status_code == 200, sp.text
    body = sp.json()
    assert [b["name"] for b in body["sentinel2"]] == ["B04", "B08"]
    assert len(body["hsi"]) == 3 and body["valid"]   # binned bands
    assert 0 < body["sentinel2"][1]["reflectance"] < 1
    out = client.get("/api/processing/spectrum", params={"cube": job_id, "lon": 0, "lat": 0})
    assert out.status_code == 422
    tile = client.get(f"/api/processing/tiles/{job_id}/corrected_60m.tif/10/490/406.png")
    assert tile.status_code == 200 and tile.content[:4] == bytes([0x89, 0x50, 0x4E, 0x47])
    assert client.get(f"/api/processing/files/{job_id}/..%2Fjob.json").status_code == 404
