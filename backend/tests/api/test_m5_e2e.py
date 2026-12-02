"""End-to-end M5: synthetic EMIT scene → HSI direct cube → unmixing → M4 on the HSI-only cube."""

import json

import numpy as np
import pytest
import rasterio

from geocore.io import RasterStack, write_scene

WL = np.linspace(400.0, 2480.0, 60)
LON0, LAT1, D = -6.95, 32.86, 0.00054     # EMIT-like lon/lat grid (≈ 60 m)
ROWS, COLS = 120, 140


def _endmembers():
    """Soil (bright, flat), vegetation (red edge), carbonate (absorption at ≈ 2340 nm)."""
    soil = 0.30 + 0.10 * (WL - 400) / 2080
    veg = np.where(WL < 700, 0.05, 0.45)
    carbonate = 0.50 - 0.25 * np.exp(-((WL - 2340) / 25) ** 2)
    return np.stack([soil, veg, carbonate], axis=1)          # (bands, 3)


@pytest.fixture(scope="module")
def hsi_scene():
    from app.core.config import get_settings

    data_dir = get_settings().data_dir
    rows, cols = np.mgrid[0:ROWS, 0:COLS]
    abundances = np.stack([np.full((ROWS, COLS), 0.2),
                           (cols < COLS // 3) * 0.8,          # vegetated west third
                           (cols >= COLS // 3) * 0.8])        # carbonate elsewhere
    abundances[:, :, ::7] = np.array([1.0, 0.0, 0.0])[:, None, None]   # pure soil columns
    cube = np.einsum("bk,krc->brc", _endmembers(), abundances).astype("float32")
    stack = RasterStack(
        data=cube, transform=(D, 0.0, LON0, 0.0, -D, LAT1), crs="EPSG:4326",
        band_names=[f"emit_b{i:03d}" for i in range(1, 61)], wavelengths_nm=WL,
        fwhm_nm=np.full(60, 30.0), good=np.ones(60, bool), quality=None)
    roi = {"type": "Polygon", "coordinates": [[
        [LON0, LAT1 - ROWS * D], [LON0 + COLS * D, LAT1 - ROWS * D],
        [LON0 + COLS * D, LAT1], [LON0, LAT1], [LON0, LAT1 - ROWS * D]]]}
    write_scene(data_dir / "interim", "m5_synth_hsi", stack, sensor="EMIT", kind="hsi",
                acquired_at="2023-08-16T14:51:51Z", roi_geojson=roi, data_dir=data_dir)
    return "m5_synth_hsi"


def _run(client, url, body):
    accepted = client.post(url, json=body)
    assert accepted.status_code == 202, accepted.text
    status = client.get(f"/api/processing/jobs/{accepted.json()['job_id']}").json()
    assert status["state"] == "succeeded", status
    return accepted.json()["job_id"], status["result"]


def test_hsi_direct_then_unmixing_then_annotation(client, hsi_scene):
    from app.services.jobs import job_dir

    cube_job, result = _run(client, "/api/processing/hsi-direct",
                            {"hsi_scene_id": hsi_scene, "params": {"hsi_bin": 1}})
    assert result["mode"] == "hsi_direct" and result["bands"] == 60
    assert 55 <= result["resolution_m"] <= 65
    folder = job_dir(cube_job)
    meta = json.loads((folder / "fused_cube_bands.json").read_text("utf-8"))
    assert meta["crs"] == "EPSG:32629" and {b["source"] for b in meta["bands"]} == {"HSI"}
    assert meta["sharpening"]["mode"] == "hsi_direct"
    with rasterio.open(folder / "preview_rgb.tif") as preview:
        assert preview.count == 3
    report = client.get(f"/api/processing/coregistration/{cube_job}/report").json()
    assert report["mode"] == "hsi_direct" and report["fusion"]["msi_band_count"] == 0

    unmix_job, result = _run(client, "/api/processing/unmixing",
                             {"cube_job_id": cube_job, "params": {"n_endmembers": 3}})
    assert result["n_endmembers"] == 3
    unmix = client.get(f"/api/processing/unmixing/{unmix_job}/report").json()
    assert unmix["n_endmembers_source"] == "utilisateur" and len(unmix["endmembers"]) == 3
    assert unmix["rmse"]["median"] < 0.01
    families = {m["absorption"]["family"] for m in unmix["endmembers"] if m["diagnostic"]}
    assert "CO₃ / Mg-OH" in families                          # the synthetic carbonate
    with rasterio.open(job_dir(unmix_job) / "abundances.tif") as src:
        abundances = src.read()
        assert src.count == 3 and src.descriptions[0].startswith("EM1")
    total = np.nansum(abundances, axis=0)[np.isfinite(abundances[0])]
    np.testing.assert_allclose(total, 1.0, atol=1e-4)
    assert client.get(f"/api/processing/rasters/{unmix_job}/abundances.tif").status_code == 200

    # M4 on the HSI-only cube: NDVI comes from the hyperspectral bands (no S2 B04/B08).
    lon = LON0 + (COLS * 0.75) * D
    lat = LAT1 - (ROWS * 0.5) * D
    seeds = [{"lon": lon + k * 2 * D, "lat": lat, "class_name": "Carbonate"} for k in range(5)]
    seg_job, result = _run(client, "/api/processing/segmentation",
                           {"cube_job_id": cube_job, "seeds": seeds,
                            "params": {"margin_m": 4000, "ndvi_max": 0.3}})
    seg = json.loads((job_dir(seg_job) / result["report"]).read_text("utf-8"))
    assert not any("NDVI indisponible" in w for w in seg["warnings"])
    assert seg["excluded"]["ndvi_px"] > 0                     # the vegetated third is masked


def test_m5_routes_reject_bad_inputs(client, hsi_scene):
    assert client.post("/api/processing/hsi-direct",
                       json={"hsi_scene_id": "absent"}).status_code == 404
    assert client.post("/api/processing/unmixing",
                       json={"cube_job_id": "0" * 32}).status_code == 404
    assert client.post("/api/processing/unmixing", json={
        "cube_job_id": "0" * 32, "params": {"n_endmembers": 1}}).status_code == 422
    assert client.get(f"/api/processing/unmixing/{'0' * 32}/report").status_code == 404


def test_svm_annotation_reports_a_cross_validated_accuracy(client, hsi_scene):
    from app.services.jobs import job_dir

    cube_job, _ = _run(client, "/api/processing/hsi-direct",
                       {"hsi_scene_id": hsi_scene, "params": {"hsi_bin": 1}})
    # Carbonate (east part, off the pure-soil columns) vs pure soil (every 7th column).
    soil = [{"lon": LON0 + (c + 0.5) * D, "lat": LAT1 - (r + 0.5) * D, "class_name": "Sol"}
            for c, r in ((56, 20), (84, 60), (112, 100))]
    carbonate = [{"lon": LON0 + (c + 0.5) * D, "lat": LAT1 - (r + 0.5) * D,
                  "class_name": "Carbonate"} for c, r in ((60, 20), (90, 60), (125, 100))]
    seg_job, result = _run(client, "/api/processing/segmentation", {
        "cube_job_id": cube_job, "seeds": soil + carbonate,
        "params": {"method": "svm", "margin_m": 4000, "svm_radius_px": 0,
                   "absorption_validation": False, "min_area_ha": 0,
                   # the soil columns are 1 px wide: a morphological opening would erase them
                   "opening_radius_px": 0, "closing_radius_px": 0}})
    seg = json.loads((job_dir(seg_job) / result["report"]).read_text("utf-8"))
    assert seg["method"]["method"] == "svm" and seg["svm"]["seeds"] == {"Carbonate": 3, "Sol": 3}
    assert seg["svm"]["cv"]["oa"] > 0.9 and "exactitude estimée" in seg["method"]["threshold_label"]
    final = {c["name"]: c["final_px"] for c in seg["classes"]}
    assert final["Carbonate"] > final["Sol"] > 0


def test_svm_needs_two_classes(client):
    seeds = [{"lon": LON0 + 0.01, "lat": LAT1 - 0.01, "class_name": "Seule"}]
    r = client.post("/api/processing/segmentation", json={
        "cube_job_id": "0" * 32, "seeds": seeds, "params": {"method": "svm"}})
    assert r.status_code == 422 and "SVM" in r.text
