import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest


def _add_job(folder, kind, age=0):
    from app.services import jobs

    job_id = uuid4().hex
    job_folder = folder / job_id
    job_folder.mkdir(parents=True)
    jobs._write_record(job_folder, {
        "job_id": job_id, "kind": kind, "params": {}, "tracked": True,
        "created_at": (datetime.now(UTC) - timedelta(days=age)).isoformat(),
    })
    return job_id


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


def test_cancel_marks_job_cancelled(client, data_dir):
    job_id = _add_job(data_dir / "jobs", "demo")
    assert client.delete(f"/api/processing/jobs/{job_id}").status_code == 204
    assert client.get(f"/api/processing/jobs/{job_id}").json()["state"] == "cancelled"


def test_cancel_all_stops_at_checkpoint_and_preserves_finished_jobs(client, tmp_path, monkeypatch):
    from celery.exceptions import Ignore

    from app.services import jobs
    from app.worker.tasks.progress import celery_progress
    from app.worker.tasks.system import demo_task

    monkeypatch.setattr(jobs, "get_settings", lambda: SimpleNamespace(jobs_dir=tmp_path))
    queued = _add_job(tmp_path, "acquisition")
    running = _add_job(tmp_path, "coregistration")
    completed = _add_job(tmp_path, "segmentation")
    jobs.finish(completed, "SUCCESS", {"result": "ok"})

    demo_task.push_request(id=running)
    try:
        progress = celery_progress(demo_task)
        progress(0.5, "fusion")
        response = client.delete("/api/processing/jobs")
        assert response.status_code == 202
        assert response.json() == {"requested": 2}
        assert client.delete("/api/processing/jobs").json() == {"requested": 0}

        assert jobs.status(queued).state == "cancelled"
        assert jobs.status(running).cancel_requested
        assert jobs.status(running).state == "running"
        assert jobs.status(completed).state == "succeeded"

        with pytest.raises(Ignore):
            progress(0.75, "fusion")
        assert jobs.status(running).state == "cancelled"
    finally:
        demo_task.pop_request()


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


def test_activity_includes_all_active_jobs_before_capped_history(client, data_dir, monkeypatch):
    from app.services import jobs

    now = datetime.now(UTC)

    def add(kind, age, meta, **fields):
        job_id = uuid4().hex
        folder = data_dir / "activity-test" / job_id
        folder.mkdir(parents=True)
        created = (now - timedelta(days=age)).isoformat()
        jobs._write_record(folder, {"job_id": job_id, "kind": kind, "params": {},
                                    "created_at": created, **fields})
        if meta["status"] != "PENDING":
            jobs.celery_app.backend.store_result(job_id, meta.get("result"), meta["status"])
        return job_id

    monkeypatch.setattr(jobs, "get_settings", lambda: SimpleNamespace(
        jobs_dir=data_dir / "activity-test"))
    for _ in range(12):
        add("report", 1, {"status": "SUCCESS", "result": {"large": "result"}})
    queued = add("acquisition", 8, {"status": "PENDING"}, tracked=True)
    running = add("coregistration", 2, {"status": "PROGRESS", "result": {
        "progress": 0.7, "step": "fusion", "message": "Fusion hybride"}})
    add("report", 10, {"status": "PENDING"})  # expired legacy record
    add("demo", 0, {"status": "STARTED"})
    feed = client.get("/api/processing/jobs").json()
    assert len(feed) == 12
    assert [j["job_id"] for j in feed[:2]] == [running, queued]
    assert feed[0]["message"] == "Fusion hybride"
    assert all("result" not in j and "params" not in j for j in feed)


def test_job_outcome_survives_result_expiry(client):
    from app.worker.celery_app import celery_app

    job_id = client.post("/api/processing/demo", params={"seconds": 0}).json()["job_id"]
    celery_app.backend.forget(job_id)
    assert client.get(f"/api/processing/jobs/{job_id}").json()["state"] == "succeeded"


def test_retained_progress_is_reconciled_after_worker_restart(client, tmp_path, monkeypatch):
    from celery.exceptions import Ignore

    from app.services import jobs, worker_activity
    from app.worker.tasks.progress import celery_progress
    from app.worker.tasks.system import demo_task

    monkeypatch.setattr(jobs, "get_settings", lambda: SimpleNamespace(jobs_dir=tmp_path))
    running, lost, cancelled = (_add_job(tmp_path, "coregistration") for _ in range(3))
    backend = jobs.celery_app.backend
    for job_id in (running, lost, cancelled):
        backend.store_result(job_id, {"progress": 0.67, "step": "fusion"}, "PROGRESS")
    (tmp_path / cancelled / "CANCELLED").touch()
    assert client.get(f"/api/processing/jobs/{cancelled}").json()["cancel_requested"]

    now = 0.0
    active = {}
    monkeypatch.setattr(worker_activity, "_checked_at", float("-inf"))
    monkeypatch.setattr(worker_activity, "_missing_since", {})
    monkeypatch.setattr(worker_activity, "monotonic", lambda: now)
    with monkeypatch.context() as inspection:
        inspection.setitem(worker_activity.celery_app.conf, "task_always_eager", False)
        inspection.setattr(
            worker_activity.celery_app.control, "inspect",
            lambda **kwargs: SimpleNamespace(active=lambda **kwargs: active),
        )

        def feed():
            return {j["job_id"]: j for j in client.get("/api/processing/jobs").json()}

        assert feed()[lost]["state"] == "running"
        now += 20  # no worker replied, so the saved status still stands
        assert feed()[cancelled]["state"] == "running"
        active = {"celery@replacement": [{"id": running}]}
        now += 5
        for _ in range(3):
            assert feed()[lost]["state"] == "running"
            now += 5
        state = feed()
        assert state[running]["state"] == "running"
        assert state[lost]["state"] == "failed"
        assert state[lost]["step"] == "interrompu"
        assert state[cancelled]["state"] == "cancelled"

    # The interrupted job cannot come back as queued when its saved Celery result expires,
    # or run again if the broker redelivers its message.
    backend.forget(lost)
    assert client.get(f"/api/processing/jobs/{lost}").json()["state"] == "failed"
    demo_task.push_request(id=lost)
    try:
        with pytest.raises(Ignore):
            celery_progress(demo_task)
    finally:
        demo_task.pop_request()
