import json


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["queue"] == "memory"


def test_demo_job_runs_and_reports_success(client, data_dir):
    r = client.post("/api/processing/demo", params={"seconds": 0, "steps": 3})
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    assert (data_dir / "jobs" / job_id / "job.json").exists()

    st = client.get(f"/api/processing/jobs/{job_id}").json()
    assert st["state"] == "succeeded"
    assert st["progress"] == 1.0
    assert st["result"]["steps"] == 3


def test_unknown_and_malicious_job_ids_are_404(client):
    assert client.get("/api/processing/jobs/deadbeef").status_code == 404
    assert client.get("/api/processing/jobs/..%2F..%2Fetc").status_code == 404
    assert client.delete("/api/processing/jobs/deadbeef").status_code == 404


def test_cancel_marks_job_cancelled(client):
    job_id = client.post("/api/processing/demo", params={"seconds": 0}).json()["job_id"]
    assert client.delete(f"/api/processing/jobs/{job_id}").status_code == 204
    assert client.get(f"/api/processing/jobs/{job_id}").json()["state"] == "cancelled"


def test_scene_stub_lists_valid_manifests_only(client, data_dir):
    good = {
        "scene_id": "emit_test",
        "sensor": "EMIT",
        "kind": "hsi",
        "acquired_at": "2022-08-19T14:02:14Z",
        "roi_geojson": {"type": "Polygon", "coordinates": []},
        "crs": "EPSG:4326",
        "raster_path": "interim/emit_test/reflectance.tif",
        "bands": [{"index": 1, "name": "b001", "wavelength_nm": 381.0, "good": True}],
    }
    for name, payload in {"emit_test": good, "broken": {"scene_id": "x"}}.items():
        folder = data_dir / "interim" / name
        folder.mkdir(exist_ok=True)
        (folder / "manifest.json").write_text(json.dumps(payload), "utf-8")
    scenes = client.get("/api/data/scenes").json()
    ids = {s["scene_id"] for s in scenes}
    assert "emit_test" in ids and "x" not in ids and "broken" not in ids
