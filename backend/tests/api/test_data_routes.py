"""PFE 1 routes and the m1.acquire task, with the network replaced by in-memory fakes."""

from types import SimpleNamespace

import numpy as np
import pytest

from geocore.io.scene import RasterStack

BBOX = [-7.95, 32.20, -7.90, 32.25]


def _s2_stack():
    data = np.full((10, 40, 50), 0.2, "float32")
    names = ["B02", "B03", "B04", "B08", "B05", "B06", "B07", "B8A", "B11", "B12"]
    wl = np.array([492, 559, 665, 833, 704, 739, 780, 864, 1610, 2186], float)
    return RasterStack(data=data, transform=(10.0, 0.0, 590_000.0, 0.0, -10.0, 3_565_000.0),
                       crs="EPSG:32629", band_names=names, wavelengths_nm=wl, fwhm_nm=None,
                       good=np.ones(10, bool), quality=np.full((40, 50), 4, "uint8"))


def _emit_stack():
    wl = np.linspace(400, 2450, 20)
    return RasterStack(data=np.full((20, 8, 9), 0.3, "float32"),
                       transform=(0.0006, 0.0, -7.95, 0.0, -0.0006, 32.25), crs="EPSG:4326",
                       band_names=[f"emit_b{i:03d}" for i in range(1, 21)], wavelengths_nm=wl,
                       fwhm_nm=np.full(20, 8.0), good=np.ones(20, bool),
                       quality=np.zeros((8, 9), "float32"))


S2_ITEM = SimpleNamespace(id="S2A_29SNR_20231127_0_L2A", datetime="2023-11-27T11:22:10Z",
                          cloud_cover=4.8, footprint={"type": "Polygon", "coordinates": []},
                          coverage_pct=100.0, epsg=32629, mgrs="29SNR", boa_offset_applied=True,
                          processing_baseline="05.09", assets={"B04": "https://x/B04.tif"})
EMIT_GRANULE = SimpleNamespace(id="EMIT_L3_RFL_002_20231127T140054",
                               datetime="2023-11-27T14:00:54Z", cloud_cover=0.0,
                               footprint={"type": "Polygon", "coordinates": []}, coverage_pct=100.0,
                               data_url="https://data.lpdaac.earthdatacloud.nasa.gov/x/g.nc",
                               size_bytes=10, size_exact=False, checksum=None,
                               checksum_algorithm=None)


@pytest.fixture()
def fake_network(monkeypatch, tmp_path):
    from app.worker.tasks import m1_tasks

    def fake_download(url, dest, **kw):
        dest.write_bytes(b"0123456789")
        return {"path": str(dest), "bytes": 10, "checksum_verified": False, "resumed": False,
                "attempts": 1}

    monkeypatch.setattr(m1_tasks, "search_s2", lambda *a, **k: [S2_ITEM])
    monkeypatch.setattr(m1_tasks, "read_s2_window",
                        lambda items, bbox, progress=None, **k: _s2_stack())
    monkeypatch.setattr(m1_tasks, "search_emit", lambda *a, **k: [EMIT_GRANULE])
    monkeypatch.setattr(m1_tasks, "download_file", fake_download)
    monkeypatch.setattr(m1_tasks, "read_emit_l3", lambda path, bbox: _emit_stack())


def test_sites_include_both_basins(client):
    sites = {s["id"]: s for s in client.get("/api/data/sites").json()}
    assert {"khouribga", "khouribga-center", "benguerir"} <= sites.keys()
    assert sites["benguerir"]["basin"].startswith("Gantour")


def test_search_validation_and_catalogue_outage(client, monkeypatch):
    bad = client.post("/api/data/search", json={"bbox": [1, 2, 0, 3], "date_from": "2023-01-01",
                                                "date_to": "2023-02-01"})
    assert bad.status_code == 422
    import requests

    from app.services import catalog

    def down(*a, **k):
        raise requests.ConnectionError("boom")

    monkeypatch.setattr(catalog, "search_s2", down)
    r = client.post("/api/data/search", json={"bbox": BBOX, "date_from": "2023-11-01",
                                              "date_to": "2023-11-30", "sensors": ["SENTINEL2"]})
    assert r.status_code == 502 and "indisponible" in r.json()["detail"]


def test_emit_refused_without_credentials_but_s2_allowed(client, monkeypatch, fake_network):
    from app.services import catalog

    monkeypatch.setattr(catalog, "earthdata_status", lambda: "missing")
    r = client.post("/api/data/acquire", json={"label": "benguerir-test", "bbox": BBOX,
                                               "emit_id": EMIT_GRANULE.id, "s2_ids": []})
    assert r.status_code == 422 and "NASA Earthdata" in r.json()["detail"]
    assert client.get("/api/data/credentials/status").json() == {"earthdata": "missing"}


def test_acquire_prepares_both_scenes_then_library_tiles_delete(client, monkeypatch, fake_network):
    from app.services import catalog
    from app.worker.tasks import m1_tasks

    monkeypatch.setattr(catalog, "earthdata_status", lambda: "token")
    monkeypatch.setattr(m1_tasks, "earthdata_status", lambda: "token")
    too_big = client.post("/api/data/acquire", json={"label": "x1", "bbox": [-9, 31, -7, 33],
                                                     "s2_ids": [S2_ITEM.id]})
    assert too_big.status_code == 422
    r = client.post("/api/data/acquire", json={"label": "benguerir-test", "bbox": BBOX,
                                               "emit_id": EMIT_GRANULE.id, "s2_ids": [S2_ITEM.id]})
    assert r.status_code == 202, r.text
    st = client.get(f"/api/processing/jobs/{r.json()['job_id']}").json()
    assert st["state"] == "succeeded", st
    scenes = st["result"]["scenes"]
    assert scenes == ["s2a_20231127T112210_benguerir-test", "emit_20231127T140054_benguerir-test"]

    listed = {s["scene_id"]: s for s in client.get("/api/data/scenes").json()}
    assert set(scenes) <= listed.keys()
    assert listed[scenes[0]]["kind"] == "msi" and listed[scenes[1]]["sensor"] == "EMIT"
    info = client.get(f"/api/data/scenes/{scenes[0]}/info").json()
    assert info["count"] == 10 and len(info["bounds_wgs84"]) == 4
    tile = client.get(f"/api/data/scenes/{scenes[0]}/tiles/10/489/412.png",
                      params={"bands": "3,2,1"})
    assert tile.status_code == 200 and tile.headers["content-type"] == "image/png"
    assert client.get(f"/api/data/scenes/{scenes[0]}/tiles/10/1/1.png",
                      params={"bands": "99"}).status_code == 422
    assert client.delete(f"/api/data/scenes/{scenes[0]}").status_code == 204
    assert client.get(f"/api/data/scenes/{scenes[0]}/info").status_code == 404
    assert client.delete("/api/data/scenes/..").status_code in (404, 405)


def test_prepared_scene_has_overviews_and_light_preview(client, monkeypatch, fake_network,
                                                        data_dir):
    import rasterio

    from app.services import catalog
    from app.worker.tasks import m1_tasks

    monkeypatch.setattr(catalog, "earthdata_status", lambda: "token")
    monkeypatch.setattr(m1_tasks, "earthdata_status", lambda: "token")
    r = client.post("/api/data/acquire", json={"label": "preview-test", "bbox": BBOX,
                                               "s2_ids": [S2_ITEM.id]})
    scene = client.get(f"/api/processing/jobs/{r.json()['job_id']}").json()["result"]["scenes"][0]
    folder = data_dir / "interim" / scene
    with rasterio.open(folder / "reflectance.tif") as src:
        assert src.overviews(1)                                   # fast low-zoom reads
    with rasterio.open(folder / "preview.tif") as prev:
        assert prev.count == 3 and prev.dtypes[0] == "uint8"
        assert prev.tags()["source_bands"] == "3,2,1"            # B04, B03, B02
    ok = client.get(f"/api/data/scenes/{scene}/tiles/10/489/412.png", params={"bands": "3,2,1"})
    assert ok.status_code == 200


def test_acquisition_retries_dns_and_transfer_without_repeating_completed_steps(
    client, monkeypatch, fake_network,
):
    import requests

    from app.services import catalog, jobs
    from app.worker.tasks import m1_tasks
    from geocore.acquisition.download import RetryableDownloadError

    monkeypatch.setattr(catalog, "earthdata_status", lambda: "token")
    monkeypatch.setattr(m1_tasks, "earthdata_status", lambda: "token")
    counts = {"s2": 0, "cmr": 0, "download": 0}
    attempts = []
    update_state = m1_tasks.acquire_task.update_state

    def track(state, meta):
        update_state(state=state, meta=meta)
        if meta["step"] == "acquisition_retry":
            attempts.append(meta)
            visible = jobs.status(m1_tasks.acquire_task.request.id)
            assert visible.state == "running"
            assert visible.message == meta["message"]

    def sentinel(*args, **kwargs):
        counts["s2"] += 1
        return _s2_stack()

    def cmr(*args, **kwargs):
        counts["cmr"] += 1
        if counts["cmr"] <= 7:
            raise requests.ConnectionError("Failed to resolve cmr.earthdata.nasa.gov")
        return [EMIT_GRANULE]

    def download(url, dest, *, partial_path, progress, **kwargs):
        counts["download"] += 1
        if counts["download"] == 1:
            partial_path.write_bytes(b"01234")
            progress(0.5, "download", "5 / 10 Mo")
            raise RetryableDownloadError("ConnectionError")
        assert partial_path.read_bytes() == b"01234"
        partial_path.write_bytes(b"0123456789")
        partial_path.replace(dest)
        return {"path": str(dest), "bytes": 10}

    monkeypatch.setattr(m1_tasks.acquire_task, "update_state", track)
    monkeypatch.setattr(m1_tasks, "read_s2_window", sentinel)
    monkeypatch.setattr(m1_tasks, "search_emit", cmr)
    monkeypatch.setattr(m1_tasks, "download_file", download)
    response = client.post("/api/data/acquire", json={
        "label": "reprise", "bbox": BBOX, "emit_id": EMIT_GRANULE.id, "s2_ids": [S2_ITEM.id],
    })
    assert response.status_code == 202
    status = jobs.status(response.json()["job_id"])
    assert status.state == "succeeded", status
    assert len(status.result["scenes"]) == 2
    assert counts == {"s2": 1, "cmr": 8, "download": 2}
    assert len(attempts) == 8
    assert "Résolution DNS impossible" in attempts[0]["message"]
    assert "dans 60 s" in attempts[-1]["message"]
    assert "5 / 10 Mo" in attempts[-1]["message"]


def test_polygon_roi_clips_strictly_and_is_kept_in_the_manifest(client, monkeypatch, fake_network):
    """Spec M1/M2: ROI drawn as a polygon, strict clipping (pixels outside → nodata)."""
    import json

    import rasterio
    from pyproj import Transformer

    from app.core.config import get_settings
    from app.services import catalog
    from app.worker.tasks import m1_tasks

    monkeypatch.setattr(catalog, "earthdata_status", lambda: "token")
    monkeypatch.setattr(m1_tasks, "earthdata_status", lambda: "token")
    x0, y1 = Transformer.from_crs(4326, 32629, always_xy=True).transform(-7.96, 32.26)
    s2 = _s2_stack()
    s2.transform = (200.0, 0.0, x0, 0.0, -200.0, y1)          # 10 × 8 km: covers the ROI
    monkeypatch.setattr(m1_tasks, "read_s2_window", lambda items, bbox, progress=None, **k: s2)
    tri = {"type": "Polygon", "coordinates": [[[-7.95, 32.20], [-7.90, 32.20], [-7.95, 32.25],
                                               [-7.95, 32.20]]]}
    bowtie = {"type": "Polygon", "coordinates": [[[-7.95, 32.20], [-7.90, 32.25], [-7.90, 32.20],
                                                  [-7.95, 32.25], [-7.95, 32.20]]]}
    bad = client.post("/api/data/acquire", json={"label": "roi-bad", "roi": bowtie,
                                                 "s2_ids": [S2_ITEM.id]})
    assert bad.status_code == 422 and "auto-intersection" in bad.text
    r = client.post("/api/data/acquire", json={"label": "roi-tri", "roi": tri,
                                               "emit_id": EMIT_GRANULE.id, "s2_ids": [S2_ITEM.id]})
    assert r.status_code == 202, r.text
    st = client.get(f"/api/processing/jobs/{r.json()['job_id']}").json()
    assert st["state"] == "succeeded", st
    assert st["result"]["roi"] == "polygone"
    emit_id = "emit_20231127T140054_roi-tri"
    assert 0.3 < st["result"]["fraction_in_roi"][emit_id] < 0.65   # triangle ≈ half, 8×9 px grid
    folder = get_settings().interim_dir / emit_id
    manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
    assert manifest["roi_geojson"] == tri
    with rasterio.open(folder / "reflectance.tif") as src:
        band = src.read(1, masked=True)
    assert band.mask[-1, -1] and not band.mask[-1, 0]   # SE pixel outside, SW pixel inside
    s2_id = "s2a_20231127T112210_roi-tri"
    assert 0 < st["result"]["fraction_in_roi"][s2_id] < 0.5   # S2 window larger than the ROI


def test_search_window_validation_and_emit_first_pairs(client, monkeypatch):
    from dataclasses import fields

    from app.services import catalog
    from geocore.acquisition import EmitGranule, S2Item

    def real(cls, ns, **changes):
        return cls(**{f.name: getattr(ns, f.name, None) for f in fields(cls)} | changes)

    bad = client.post("/api/data/search", json={
        "bbox": BBOX, "date_from": "2023-11-01", "date_to": "2023-11-30",
        "s2_window_days": 8, "s2_max_window_days": 5})
    assert bad.status_code == 422 and "élargie" in bad.text
    seen = {}

    def fake_s2(bbox, date_from, date_to, **k):
        seen["s2"] = (date_from, date_to)
        return [real(S2Item, S2_ITEM, id=f"S2A_29SNR_202311{d}_0_L2A",
                     datetime=f"2023-11-{d}T11:22:10Z") for d in ("22", "27")]

    monkeypatch.setattr(catalog, "search_emit", lambda *a, **k: [real(EmitGranule, EMIT_GRANULE)])
    monkeypatch.setattr(catalog, "search_s2", fake_s2)
    body = client.post("/api/data/search", json={
        "bbox": BBOX, "date_from": "2023-11-01", "date_to": "2023-11-30"}).json()
    assert seen["s2"] == ("2023-10-22", "2023-12-10")        # ±10 d margin around the period
    (pair,) = body["pairs"]
    assert pair["s2_dates"] == ["2023-11-22", "2023-11-27"] and pair["eligible"]
    assert pair["window_days"] == 10.0 and "score" not in pair   # 11-22 is 5 d 2.6 h away


def test_multi_date_acquisition_builds_a_traceable_composite(client, monkeypatch, fake_network,
                                                             data_dir):
    import json
    from types import SimpleNamespace as NS

    from app.services import catalog
    from app.worker.tasks import m1_tasks
    from geocore.acquisition.composite import CompositeResult

    monkeypatch.setattr(catalog, "earthdata_status", lambda: "token")
    monkeypatch.setattr(m1_tasks, "earthdata_status", lambda: "token")
    other = NS(**{**S2_ITEM.__dict__, "id": "S2B_29SNR_20231122_0_L2A",
                  "datetime": "2023-11-22T11:22:10Z"})
    seen = {}
    monkeypatch.setattr(m1_tasks, "search_s2", lambda bbox, d0, d1, **k: (
        seen.setdefault("range", (d0, d1)), [S2_ITEM, other])[1])

    def fake_composite(items, bbox, *, method, crs, progress=None, **k):
        seen.update(method=method, crs=crs, ids=sorted(i.id for i in items))
        stack = _s2_stack()
        stack.quality = np.full((40, 50), 0b11, "uint16")
        return CompositeResult(stack=stack, dates=["2023-11-22", "2023-11-27"],
                               items_by_date={}, clear_fraction=[0.8, 0.95],
                               covered_fraction=0.99, method=method)

    monkeypatch.setattr(m1_tasks, "composite_s2", fake_composite)
    r = client.post("/api/data/acquire", json={
        "label": "composite-test", "bbox": BBOX, "emit_id": EMIT_GRANULE.id,
        "s2_ids": [S2_ITEM.id, other.id], "s2_composite": "mean"})
    st = client.get(f"/api/processing/jobs/{r.json()['job_id']}").json()
    assert st["state"] == "succeeded", st
    scene = st["result"]["scenes"][0]
    assert scene == "s2comp_20231127T112210_composite-test"      # reference = nearest to EMIT
    assert seen["range"] == ("2023-11-22", "2023-11-27") and seen["method"] == "mean"
    assert seen["crs"] == "EPSG:32629" and len(seen["ids"]) == 2
    prov = json.loads((data_dir / "raw" / "sentinel2" / scene / "provenance.json").read_text())
    assert prov["composite"]["quality_bits"] == {"0": "2023-11-22", "1": "2023-11-27"}
    assert prov["composite"]["reference_date"] == "2023-11-27"
    import rasterio

    with rasterio.open(data_dir / "interim" / scene / "quality.tif") as q:
        assert q.dtypes[0] == "uint16" and int(q.read(1)[0, 0]) == 3
    bad = client.post("/api/data/acquire", json={"label": "x2", "bbox": BBOX,
                                                 "s2_ids": [S2_ITEM.id], "s2_composite": "max"})
    assert bad.status_code == 422


def test_acquire_accepts_every_item_a_full_composite_window_can_hold(client, monkeypatch):
    """16 dates × 2 tiles × 2 datastrips (…_0_L2A and …_1_L2A) = 64 ids must not be refused."""
    from app.schemas.acquisition import AcquireRequest

    ids = [f"S2A_29S{t}R_202311{d:02d}_{k}_L2A" for d in range(1, 17) for t in "NP" for k in "01"]
    ids += [f"S2B_29SQR_202311{d:02d}_0_L2A" for d in range(1, 17)]          # 80 items in all
    AcquireRequest(label="window-max", bbox=BBOX, s2_ids=ids)
    with pytest.raises(ValueError):
        AcquireRequest(label="window-max", bbox=BBOX, s2_ids=ids * 2)


def test_composite_reference_date_skips_a_date_that_barely_covers_the_area():
    """Youssoufia: 08-17 is nearest to EMIT but covers 3 % → 08-14 (86 %) gives grid and date."""
    from types import SimpleNamespace as NS

    from app.worker.tasks.m1_tasks import reference_item

    def item(day, cover):
        return NS(id=f"S2A_29SNR_{day.replace('-', '')}_0_L2A", datetime=f"{day}T11:22:10Z",
                  coverage_pct=cover)

    items = [item("2023-08-12", 4.0), item("2023-08-14", 86.0), item("2023-08-17", 3.0),
             item("2023-08-19", 82.0)]
    days = ["2023-08-12", "2023-08-14", "2023-08-17", "2023-08-19"]
    emit = "EMIT_L2A_RFL_001_20230816T145151"
    assert reference_item(items, days, emit).id == "S2A_29SNR_20230814_0_L2A"
    assert reference_item(items, days, None).id == "S2A_29SNR_20230819_0_L2A"
    low = [item("2023-08-12", 10.0), item("2023-08-17", 30.0)]
    assert reference_item(low, ["2023-08-12", "2023-08-17"], emit).id.endswith("20230817_0_L2A")
