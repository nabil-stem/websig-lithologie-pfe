"""HSI-direct chain on one prepared EMIT scene, through the real API routes (Celery eager).

EMIT alone → hyperspectral cube (M5) → spectral unmixing (M5) → annotation (M4) with seeds put
automatically on the purest pixels of the two most abundant materials that have a SWIR absorption.

Usage (backend venv):  python lab/pipeline/run_hsi_direct.py emit_<…>_youssoufia out.json
"""
import json
import os
import sys
import time

os.environ.setdefault("WEBSIG_CELERY_BROKER_URL", "memory://")
os.environ.setdefault("WEBSIG_CELERY_RESULT_BACKEND", "cache+memory://")
os.environ.setdefault("WEBSIG_CELERY_ALWAYS_EAGER", "true")

import numpy as np  # noqa: E402
import rasterio  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pyproj import Transformer  # noqa: E402

from app.main import app  # noqa: E402
from app.services.jobs import job_dir  # noqa: E402

scene_id, out = sys.argv[1:3]
log = {"scene": scene_id, "seconds": {}}


def done(client, accepted, name, started):
    status = client.get(f"/api/processing/jobs/{accepted['job_id']}").json()
    log["seconds"][name] = round(time.time() - started, 1)
    print(f"[{name}] {status['state']} in {log['seconds'][name]} s", flush=True)
    assert status["state"] == "succeeded", status
    return accepted["job_id"], status["result"]


with TestClient(app) as client:
    t = time.time()
    cube_job, result = done(client, client.post("/api/processing/hsi-direct", json={
        "hsi_scene_id": scene_id}).json(), "hsi_direct", t)
    log["hsi_direct"] = result

    t = time.time()
    unmix_job, result = done(client, client.post("/api/processing/unmixing", json={
        "cube_job_id": cube_job, "params": {"spectral_range": "swir"}}).json(), "unmixing", t)
    report = client.get(f"/api/processing/unmixing/{unmix_job}/report").json()
    log["unmixing"] = {k: report[k] for k in ("n_endmembers", "hysime_estimate", "rmse",
                                              "processing")}
    log["endmembers"] = [{k: m[k] for k in ("label", "title", "mean_abundance", "absorption",
                                             "confidence")} for m in report["endmembers"]]
    for m in log["endmembers"]:
        print("  ", m["title"], m["mean_abundance"], m["absorption"]["position_nm"], m["confidence"])

    # Seeds: 6 purest pixels of the two most abundant endmembers with a SWIR absorption.
    chosen = [m for m in report["endmembers"] if m["diagnostic"]][:2]
    seeds = []
    with rasterio.open(job_dir(unmix_job) / "abundances.tif") as src:
        to_wgs = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True)
        for m in chosen:
            band = src.read(m["index"])
            flat = np.where(np.isfinite(band), band, -1).ravel()
            for i in np.argsort(flat)[::-1][:6]:
                r, c = divmod(int(i), band.shape[1])
                lon, lat = to_wgs.transform(*src.xy(r, c))
                seeds.append({"lon": lon, "lat": lat, "class_name": m["absorption"]["family"]})
    t = time.time()
    seg_job, result = done(client, client.post("/api/processing/segmentation", json={
        "cube_job_id": cube_job, "seeds": seeds,
        "params": {"margin_m": 3000, "sam_threshold_deg": 3.0}}).json(), "segmentation", t)
    seg = json.loads((job_dir(seg_job) / result["report"]).read_text("utf-8")) \
        if isinstance(result, dict) and result.get("report") else result
    log["segmentation"] = {"classes": [{k: c[k] for k in ("name", "seeds_used", "final_px",
                                                          "final_area_ha")}
                                       for c in seg.get("classes", [])],
                           "warnings": seg.get("warnings"), "excluded": seg.get("excluded")}
    print(json.dumps(log["segmentation"], ensure_ascii=False, indent=1))

with open(out, "w", encoding="utf-8") as f:
    json.dump(log, f, indent=1, ensure_ascii=False, default=str)
print("done", out)
