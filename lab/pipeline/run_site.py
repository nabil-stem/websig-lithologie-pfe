"""Run the application's own pipeline on one site, end to end, through the real API routes.

search (EMIT first) → acquisition (EMIT download + Sentinel-2 composite) → recalage + fusion (M3).
Celery runs eagerly in-process (same code path as the API tests); scenes go to the real data dir.

Usage (backend venv):  python lab/pipeline/run_site.py youssoufia 2023-08-01 2023-08-31 out.json
"""
import json
import os
import sys
import time

os.environ.setdefault("WEBSIG_CELERY_BROKER_URL", "memory://")
os.environ.setdefault("WEBSIG_CELERY_RESULT_BACKEND", "cache+memory://")
os.environ.setdefault("WEBSIG_CELERY_ALWAYS_EAGER", "true")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

site_id, date_from, date_to, out = sys.argv[1:5]
log = {"site": site_id, "steps": {}}


def step(name, started):
    log["steps"][name] = round(time.time() - started, 1)
    print(f"[{name}] {log['steps'][name]} s", flush=True)


with TestClient(app) as client:
    site = next(s for s in client.get("/api/data/sites").json() if s["id"] == site_id)
    t = time.time()
    found = client.post("/api/data/search", json={
        "bbox": site["bbox"], "date_from": date_from, "date_to": date_to, "max_cloud": 20}).json()
    pair = found["pairs"][0]
    log["pair"] = pair
    step("search", t)
    print(json.dumps(pair, indent=1), flush=True)

    t = time.time()
    job = client.post("/api/data/acquire", json={
        "label": site_id, "bbox": site["bbox"], "emit_id": pair["emit_id"],
        "s2_ids": pair["s2_ids"], "s2_composite": "median"}).json()
    status = client.get(f"/api/processing/jobs/{job['job_id']}").json()
    step("acquisition", t)
    assert status["state"] == "succeeded", status
    scenes = status["result"]["scenes"]
    log["scenes"] = scenes
    msi = next(s for s in scenes if s.startswith("s2"))
    hsi = next(s for s in scenes if s.startswith("emit"))

    t = time.time()
    job = client.post("/api/processing/coregistration", json={
        "hsi_scene_id": hsi, "msi_scene_id": msi, "params": {"sharpening": "hybrid"}}).json()
    status = client.get(f"/api/processing/jobs/{job['job_id']}").json()
    step("coregistration", t)
    assert status["state"] == "succeeded", status
    report = client.get(f"/api/processing/coregistration/{job['job_id']}/report").json()
    log["coregistration_job"] = job["job_id"]
    log["report"] = report

with open(out, "w", encoding="utf-8") as f:
    json.dump(log, f, indent=1, ensure_ascii=False, default=str)
print("done", out)
