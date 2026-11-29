"""End-to-end M4 on a synthetic Ouled-Abdoun-like scene written as a fused cube (COG + sidecar).

Layout (10 m pixels, 150 × 150, UTM 29N):
  ┌──────────── background (bright, slope down) ─────────────┐
  │ Phosphate block   rows 10–49, cols 10–49                  │
  │ Dolomite block    rows 10–49, cols 90–129 (CO₃ 2320 nm)   │
  │ Marl block        rows 90–129, cols 10–49 (Al-OH 2205 nm) │
  │ Vegetation field  rows 90–129, cols 90–129 (NDVI ≫ 0.3)   │
  │ Phosphate look-alike rows 65–74, cols 65–74 (disconnected)│
  └──────────────────────────────────────────────────────────┘
"""

import json
import uuid

import numpy as np
import pytest
import rasterio
from pyproj import Transformer
from rasterio.transform import Affine
from shapely.geometry import Point, shape

X0, Y1, RES, N = 700_000.0, 3_630_000.0, 10.0, 150
WL = np.arange(450.0, 2451.0, 20.0)       # 101 HSI bands
BLOCKS = {
    "Phosphate": (10, 50, 10, 50),
    "Calcaire / dolomie": (10, 50, 90, 130),
    "Marne / argile": (90, 130, 10, 50),
}
VEG = (90, 130, 90, 130)
LOOKALIKE = (65, 75, 65, 75)
CARB_PHOS = (10, 50, 50, 60)   # carbonate-rich phosphate bed touching the clean phosphate block


def _dip(center, depth, width=25.0):
    return 1 - depth * np.exp(-0.5 * ((WL - center) / width) ** 2)


SPECTRA = {
    "Phosphate": (0.30 + 0.12 * (WL - 450) / 2000) * _dip(2330, 0.02),
    "Calcaire / dolomie": np.full(WL.size, 0.45) * _dip(2320, 0.25),
    "Marne / argile": (0.25 + 0.05 * (WL - 450) / 2000) * _dip(2205, 0.18) * _dip(1000, 0.05, 150),
    "carb_phos": (0.30 + 0.12 * (WL - 450) / 2000) * _dip(2330, 0.15),
    "background": 0.42 - 0.15 * (WL - 450) / 2000,
    "vegetation": np.where(WL < 700, 0.05, 0.45) * _dip(1450, 0.3, 60),
}


def _pixel_center(row, col):
    return X0 + (col + 0.5) * RES, Y1 - (row + 0.5) * RES


def _lonlat(row, col):
    return Transformer.from_crs("EPSG:32629", "EPSG:4326", always_xy=True).transform(
        *_pixel_center(row, col))


@pytest.fixture(scope="module")
def cube_job(tmp_path_factory):
    from app.core.config import get_settings

    rng = np.random.default_rng(7)
    hsi = np.empty((WL.size, N, N), "float32")
    hsi[:] = SPECTRA["background"][:, None, None]
    for name, (r0, r1, c0, c1) in BLOCKS.items():
        hsi[:, r0:r1, c0:c1] = SPECTRA[name][:, None, None]
    r0, r1, c0, c1 = LOOKALIKE
    hsi[:, r0:r1, c0:c1] = SPECTRA["Phosphate"][:, None, None]
    r0, r1, c0, c1 = CARB_PHOS
    hsi[:, r0:r1, c0:c1] = SPECTRA["carb_phos"][:, None, None]
    r0, r1, c0, c1 = VEG
    hsi[:, r0:r1, c0:c1] = SPECTRA["vegetation"][:, None, None]
    hsi *= rng.uniform(0.92, 1.08, size=(1, N, N)).astype("float32")      # illumination
    hsi *= 1 + rng.normal(0, 0.003, size=hsi.shape).astype("float32")     # sensor noise
    red, nir = hsi[np.argmin(abs(WL - 650))], hsi[np.argmin(abs(WL - 850))]
    data = np.concatenate([red[None], nir[None], hsi])                     # B04, B08, HSI…

    job_id = uuid.uuid4().hex
    folder = get_settings().jobs_dir / job_id
    folder.mkdir(parents=True)
    record = {"job_id": job_id, "kind": "coregistration", "params": {},
              "created_at": "2026-11-29T00:00:00Z"}
    (folder / "job.json").write_text(json.dumps(record))
    with rasterio.open(folder / "fused_cube.tif", "w", driver="GTiff", width=N, height=N,
                       count=data.shape[0], dtype="int16", nodata=-9999, crs="EPSG:32629",
                       transform=Affine(RES, 0, X0, 0, -RES, Y1), tiled=True,
                       blockxsize=64, blockysize=64, interleave="pixel") as dst:
        dst.write(np.rint(data * 10_000).astype("int16"))
    s2 = {"source": "Sentinel-2", "fwhm_nm": None}
    bands = [{"index": 1, "name": "B04", "wavelength_nm": 664.9, **s2},
             {"index": 2, "name": "B08", "wavelength_nm": 832.9, **s2}]
    bands += [{"index": i + 3, "name": f"HSI_b{i + 1:03d}", "source": "HSI",
               "wavelength_nm": float(w), "fwhm_nm": 8.0} for i, w in enumerate(WL)]
    (folder / "fused_cube_bands.json").write_text(json.dumps({
        "crs": "EPSG:32629", "transform": [RES, 0, X0, 0, -RES, Y1], "width": N, "height": N,
        "scale": 10_000, "nodata": -9999, "bands": bands}))
    return job_id


def _seeds():
    seeds = []
    for name, (r0, r1, c0, c1) in BLOCKS.items():
        rc, cc = (r0 + r1) // 2, (c0 + c1) // 2
        for i, (dr, dc) in enumerate([(0, 0), (-8, -8), (8, 8), (-8, 8), (8, -8)]):
            lon, lat = _lonlat(rc + dr, cc + dc)
            seeds.append({"lon": lon, "lat": lat, "class_name": name, "source": "click",
                          "id": f"{name[:3]}-{i}"})
    lon, lat = _lonlat(110, 110)   # a "phosphate" seed mistakenly placed in a vegetated field
    seeds.append({"lon": lon, "lat": lat, "class_name": "Phosphate", "source": "click",
                  "id": "veg"})
    seeds.append({"lon": -5.0, "lat": 34.0, "class_name": "Phosphate", "source": "csv",
                  "id": "far"})
    return seeds


def _run(client, cube_job, params):
    r = client.post("/api/processing/segmentation",
                    json={"cube_job_id": cube_job, "seeds": _seeds(), "params": params})
    assert r.status_code == 202, r.text
    job = r.json()["job_id"]
    st = client.get(f"/api/processing/jobs/{job}").json()
    assert st["state"] == "succeeded", st
    report = client.get(f"/api/processing/segmentation/{job}/report").json()
    fc = client.get(f"/api/processing/segmentation/{job}/geojson").json()
    return job, report, fc


def test_presets_and_csv_import_lambert(client):
    p = client.get("/api/processing/segmentation/presets").json()
    assert "Phosphate" in [x["name"] for x in p["lithologies"]] and "EPSG:26191" in p["csv_crs"]
    x, y = Transformer.from_crs("EPSG:4326", "EPSG:26191", always_xy=True).transform(-6.9, 32.85)
    csv = f"Sondage;X;Y;Faciès\nKH-1;{x:.1f};{y:.1f};Phosphate\nKH-2;bad;1;Silex\n".encode("cp1252")
    r = client.post("/api/processing/seeds/csv", data={"crs": "EPSG:26191"},
                    files={"file": ("forages.csv", csv, "text/csv")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows_read"] == 2 and len(body["seeds"]) == 1 and body["errors"][0]["line"] == 3
    assert abs(body["seeds"][0]["lon"] + 6.9) < 1e-5


def test_random_walker_needs_two_classes(client, cube_job):
    one = [s for s in _seeds() if s["class_name"] == "Phosphate"]
    r = client.post("/api/processing/segmentation", json={
        "cube_job_id": cube_job, "seeds": one, "params": {"method": "random_walker"}})
    assert r.status_code == 422 and "deux classes" in r.text


def test_region_growing_maps_each_lithology_where_the_geologist_put_seeds(client, cube_job):
    job, report, fc = _run(client, cube_job, {"min_area_ha": 0.1})
    classes = {c["name"]: c for c in report["classes"]}
    block_px = 40 * 40
    for name in BLOCKS:
        c = classes[name]
        assert c["seeds_used"] == 5
        assert 0.85 * block_px <= c["final_px"] <= 1.05 * block_px, (name, c)
        assert c["mean_sam_deg"] is not None and c["mean_sam_deg"] < 3
    # Vegetated seed and far-away seed are rejected with a reason, not silently dropped.
    reasons = {r["id"]: r["reason"] for r in report["seeds_rejected"]}
    assert "végétation" in reasons["veg"] and "hors" in reasons["far"]
    assert report["excluded"]["ndvi_px"] >= 40 * 40 * 0.9
    sens = report["excluded"]["ndvi_fraction_by_threshold"]     # ADR-003 sensitivity analysis
    assert set(sens) == {"0.2", "0.3", "0.4"} and sens["0.2"] >= sens["0.3"] >= sens["0.4"] > 0
    # Disconnected look-alike is NOT annexed by region growing (spatial constraint).
    lon, lat = _lonlat(70, 70)
    assert not any(shape(f["geometry"]).contains(Point(lon, lat)) for f in fc["features"])
    # Geolocation round trip: every seed sits inside a polygon of its own class.
    for s in _seeds()[:15]:
        owners = {f["properties"]["class"] for f in fc["features"]
                  if shape(f["geometry"]).contains(Point(s["lon"], s["lat"]))}
        assert owners == {s["class_name"]}, s
    props = fc["features"][0]["properties"]
    assert {"class", "code", "color", "area_ha", "mean_sam_deg"} <= props.keys()
    assert abs(classes["Phosphate"]["final_area_ha"] - 16.0) < 2.0       # 40×40 px × 100 m²
    files = {f["name"] for f in client.get(f"/api/processing/files/{job}").json()}
    assert {"segmentation.geojson", "segmentation.gpkg", "segmentation_shp.zip",
            "segmentation_mask.tif", "graines.geojson", "segmentation_report.json"} <= files
    r = client.get(f"/api/processing/segmentation/{job}/export", params={"format": "shp"},
                   follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"].endswith("segmentation_shp.zip")


def test_swir_validation_separates_carbonate_rich_phosphate(client, cube_job):
    """The carbonate-rich bed is spectrally close (SAM annexes it) but has a CO₃ 2330 nm dip far
    from the clean-phosphate seeds: the ADR-001 validation must remove it."""
    _, loose, _ = _run(client, cube_job, {"absorption_validation": False, "min_area_ha": 0})
    _, checked, fc = _run(client, cube_job, {"min_area_ha": 0})
    p_loose = {c["name"]: c for c in loose["classes"]}["Phosphate"]
    p_checked = {c["name"]: c for c in checked["classes"]}["Phosphate"]
    bed_px = 40 * 10
    assert p_loose["final_px"] >= 1600 + 0.8 * bed_px          # SAM alone annexes the bed
    assert p_checked["propagated_px"] - p_checked["after_absorption_px"] >= 0.8 * bed_px
    assert p_checked["final_px"] <= 1600 * 1.05
    lon, lat = _lonlat(30, 55)                                  # middle of the carbonate-rich bed
    assert not any(shape(f["geometry"]).contains(Point(lon, lat)) for f in fc["features"]
                   if f["properties"]["class"] == "Phosphate")
    assert checked["absorption"]["Phosphate"]["co3_2330"]["removed"] >= 0.8 * bed_px


def test_random_walker_runs_with_several_classes(client, cube_job):
    _, report, fc = _run(client, cube_job, {"method": "random_walker", "min_area_ha": 0.1})
    classes = {c["name"]: c for c in report["classes"]}
    assert all(classes[n]["final_px"] > 0.7 * 1600 for n in BLOCKS)
    assert report["method"]["method"] == "random_walker" and fc["features"]


def test_calibration_sweep_on_synthetic_ground_truth(cube_job):
    """Ground truth = 30 points per lithology spread over each block; whole 100 m cells go to
    seeds or validation. The sweep must rank settings and recommend one with high macro-F1."""
    from app.core.config import get_settings
    from app.services.calibration import calibrate
    from geocore.m4_segmentation.calibration import spatial_block_split
    from geocore.m4_segmentation.seeds import Seed

    rng = np.random.default_rng(3)
    truth = []
    for name, (r0, r1, c0, c1) in BLOCKS.items():
        for _ in range(30):
            r, c = rng.integers(r0 + 3, r1 - 3), rng.integers(c0 + 3, c1 - 3)
            lon, lat = _lonlat(r, c)
            truth.append(Seed(lon, lat, name, "csv"))
    seeds, val, split = spatial_block_split(truth, block_m=100.0)
    cells = lambda pts: {(int((x - X0) // 100), int((Y1 - y) // 100))  # noqa: E731
                         for x, y in (Transformer.from_crs(4326, 32629, always_xy=True)
                                      .transform(p.lon, p.lat) for p in pts)}
    assert not cells(seeds) & cells(val), "a spatial block was shared between seeds and validation"
    assert all(s["spatially_independent"] for s in split.values())

    out = calibrate(get_settings().jobs_dir / cube_job, truth, thresholds_deg=(1.0, 3.0),
                    block_m=100.0, base_params={"min_area_ha": 0.1})
    assert len(out["rows"]) == 4 and out["recommended"] is not None
    best = out["recommended"]
    assert best["macro_f1"] > 0.9 and best["coverage"] >= 0.5
    first = out["rows"][0]
    assert first["accuracy_ci95"] is not None and "meets_target" in first
    some = next(iter(first["per_class"].values()))
    assert "users_accuracy_ci95" in some and "producers_accuracy_ci95" in some
    row = next(r for r in out["rows"]
               if r["sam_threshold_deg"] == 3.0 and r["absorption_validation"])
    assert set(row["confusion"]) == set(BLOCKS)


def test_adaptive_sam_threshold_targets_a_coverage(client, cube_job):
    """`sam_auto_coverage` derives the SAM angle from the data (site-adaptive, ADR-003)."""
    _, low, _ = _run(client, cube_job, {"sam_auto_coverage": 0.3, "min_area_ha": 0})
    _, high, _ = _run(client, cube_job, {"sam_auto_coverage": 0.8, "min_area_ha": 0})
    assert low["method"]["threshold_label"].startswith("auto ")
    total = lambda r: sum(c["propagated_px"] for c in r["classes"])  # noqa: E731
    assert total(high) > total(low)


def _fake_registration(folder):
    """Minimal M3 outputs so the report draws its registration section."""
    (folder / "report.json").write_text(json.dumps({
        "inputs": {"hsi": {"scene_id": "emit_20231127T140054_benguerir", "sensor": "EMIT",
                           "acquired_at": "2023-11-27T14:00:54+00:00"},
                   "msi": {"scene_id": "s2a_20231127T112218_benguerir", "sensor": "SENTINEL2",
                           "acquired_at": "2023-11-27T11:22:18+00:00"},
                   "time_gap_hours": 2.6, "clear_fraction": 0.98},
        "convention": "dy>0 = south, dx>0 = east (pixels)",
        "grid": {"rows": 300, "cols": 300, "resolution_m": 60.0},
        "windows": {"total": 4, "measured": 3, "reliable": 3, "rejected": 1},
        "model": {"kind": "translation", "selection": {"reason": "gain affine < 20 %"}},
        "shift_at_center": {"dy_px": -0.09, "dx_px": 0.23, "north_m": 5.3, "east_m": 13.6,
                            "std_error_m": 3.5},
        "rmse": {"before_m": 23.2, "after_m": 18.9},
        "holdout": {"holdout_windows": 2, "holdout_residual_m": 19.4},
        "absolute_accuracy": {"indicative_m": 20.7, "note": "Indicatif"},
        "limitations": ["RMSE = dispersion des décalages"],
        "fusion": {"band_count": 103, "msi_band_count": 2, "hsi_band_count": 101,
                   "width": N, "height": N, "crs": "EPSG:32629"}}))
    (folder / "windows.csv").write_text(
        "row_center_px,col_center_px,valid_fraction,dy_px,dx_px,quality,r,reliable,split\n"
        "64.0,64.0,0.9,,,,,False,fit\n64.0,128.0,0.96,0.16,0.75,0.7,0.69,True,holdout\n"
        "128.0,64.0,0.97,-0.1,0.2,0.8,0.8,True,fit\n128.0,128.0,0.97,-0.2,0.1,0.8,0.8,True,fit\n")


def test_geologist_report_html_and_dossier(client, cube_job):
    """Report = escaped notes, numbered figures, CSP header; ZIP = figures, CSV, GIS layers."""
    import io
    import zipfile

    from app.core.config import get_settings

    _fake_registration(get_settings().jobs_dir / cube_job)
    job, _, _ = _run(client, cube_job, {"min_area_ha": 0.1})
    notes = "# Observations de terrain\nBanc <script>alert(1)</script>\n\n- point 1\n- point 2"
    r = client.post(f"/api/processing/segmentation/{job}/rapport",
                    json={"title": "Benguerir <b>test</b>", "author": "Géologue OCP",
                          "notes": notes})
    assert r.status_code == 202, r.text
    rid = r.json()["job_id"]
    st = client.get(f"/api/processing/jobs/{rid}").json()
    assert st["state"] == "succeeded", st
    keys = [f["key"] for f in st["result"]["figures"]]
    assert keys == ["workflow", "registration", "map", "surfaces", "spectra", "band_depths",
                    "ndvi"]

    page = client.get(f"/api/processing/rapports/{rid}")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "script-src" not in page.headers["content-security-policy"]
    assert "default-src 'none'" in page.headers["content-security-policy"]
    html = page.text
    assert "<script" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "Benguerir &lt;b&gt;test&lt;/b&gt;" in html
    assert "<h3>Observations de terrain</h3>" in html and "<li>point 1</li>" in html
    assert "Figure 7" in html and "13,6 m vers l&#x27;est" in html
    assert html.count("data:image/png;base64,") == 7
    assert "Gantour" in html                      # site resolved from the scene id

    z = client.get(f"/api/processing/files/{rid}/rapport_lithologique.zip")
    assert z.status_code == 200
    names = set(zipfile.ZipFile(io.BytesIO(z.content)).namelist())
    assert {"rapport.html", "LISEZMOI.txt", "figures/03_map.png", "figures/03_map.svg",
            "donnees/classes.csv", "donnees/spectres_moyens.csv",
            "donnees/profondeurs_bandes.csv", "donnees/graines.csv",
            "donnees/recalage_fenetres.csv", "sig/segmentation.gpkg"} <= names
    classes = zipfile.ZipFile(io.BytesIO(z.content)).read("donnees/classes.csv")
    text = classes.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("classe;couleur;") and "Phosphate" in text

    assert client.post("/api/processing/segmentation/" + "0" * 32 + "/rapport",
                       json={}).status_code == 404
    assert client.get("/api/processing/rapports/" + "0" * 32).status_code == 404


def test_field_validation_plan_assessment_and_report(client, cube_job):
    """Plan (GeoJSON/CSV/GPX) → filled field form → error matrix → report section 7."""
    job, _, _ = _run(client, cube_job, {"min_area_ha": 0.1})
    base = f"/api/processing/segmentation/{job}"
    assert client.get(f"{base}/validation").status_code == 404
    plan = client.get(f"{base}/validation-plan",
                      params={"per_class": 5, "min_distance_m": 60}).json()
    strata = {s["name"]: s["points"] for s in plan["strata"]}
    assert all(strata[name] == 5 for name in BLOCKS) and plan["features"]
    assert not any("antérieure" in w for w in plan["warnings"])   # valid-data mask was written
    gpx = client.get(f"{base}/validation-plan", params={"per_class": 5, "min_distance_m": 60,
                                                         "format": "gpx"})
    assert gpx.status_code == 200 and gpx.text.count("<wpt ") == len(plan["features"])
    form = client.get(f"{base}/validation-plan",
                      params={"per_class": 5, "min_distance_m": 60, "format": "csv"})
    assert "attachment" in form.headers["content-disposition"]
    lines = form.content.decode("utf-8-sig").splitlines()
    filled, changed = [lines[0]], False
    for line in lines[1:]:
        cells = line.split(";")
        cells[6] = cells[1]
        if cells[1] == "Phosphate" and not changed:   # one commission error
            cells[6], changed = "Marne / argile", True
        filled.append(";".join(cells))
    r = client.post(f"{base}/validation",
                    files={"file": ("terrain.csv", "\n".join(filled).encode("utf-8"), "text/csv")})
    assert r.status_code == 200, r.text
    val = r.json()
    n = len(lines) - 1
    assert val["n_points"] == n
    assert val["overall_accuracy"] == pytest.approx((n - 1) / n)
    assert val["matrix"]["Phosphate"]["Marne / argile"] == 1
    assert client.get(f"{base}/validation").json()["n_points"] == n
    bad = client.post(f"{base}/validation", files={"file": ("x.csv", b"a;b\n1;2\n", "text/csv")})
    assert bad.status_code == 422 and "classe_observee" in bad.text

    rid = client.post(f"{base}/rapport", json={}).json()["job_id"]
    st = client.get(f"/api/processing/jobs/{rid}").json()
    assert st["state"] == "succeeded", st
    assert "validation" in [f["key"] for f in st["result"]["figures"]]
    html = client.get(f"/api/processing/rapports/{rid}").text
    assert "7. Validation de terrain" in html and "Matrice d&#x27;erreur" in html
