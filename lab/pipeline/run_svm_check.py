"""Real-data check of the M4 SVM against region growing, through the API (Celery eager).

Uses the latest EMIT-only cube and its latest unmixing job: for the 3 most abundant materials,
8 seeds each on the purest pixels, at least 10 pixels (600 m) apart so they are independent.
Usage (backend venv): python lab/pipeline/run_svm_check.py out.json
"""
import json
import os
import sys

os.environ.setdefault("WEBSIG_CELERY_BROKER_URL", "memory://")
os.environ.setdefault("WEBSIG_CELERY_RESULT_BACKEND", "cache+memory://")
os.environ.setdefault("WEBSIG_CELERY_ALWAYS_EAGER", "true")

import numpy as np  # noqa: E402
import rasterio  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pyproj import Transformer  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.services.jobs import job_dir  # noqa: E402


def latest(kind, predicate=lambda d: True):
    jobs = sorted(get_settings().jobs_dir.glob("*/job.json"), key=lambda p: p.stat().st_mtime)
    for path in reversed(jobs):
        record = json.loads(path.read_text("utf-8"))
        if record["kind"] == kind and predicate(path.parent):
            return path.parent.name, record
    raise SystemExit(f"no {kind} job")


cube_job, _ = latest("hsi_direct", lambda d: (d / "fused_cube.tif").exists())
unmix_job, _ = latest("unmixing", lambda d: (d / "abundances.tif").exists() and json.loads(
    (d / "job.json").read_text("utf-8"))["params"]["cube_job_id"] == cube_job)
report = json.loads((job_dir(unmix_job) / "unmixing_report.json").read_text("utf-8"))

seeds = []
with rasterio.open(job_dir(unmix_job) / "abundances.tif") as src:
    to_wgs = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True)
    for member in report["endmembers"][:3]:
        band = src.read(member["index"])
        order = np.argsort(np.where(np.isfinite(band), band, -1).ravel())[::-1]
        picked = []
        for i in order:
            r, c = divmod(int(i), band.shape[1])
            if all((r - pr) ** 2 + (c - pc) ** 2 >= 100 for pr, pc in picked):
                picked.append((r, c))
            if len(picked) == 8:
                break
        name = f"{member['label']} {member['absorption']['family'] if member['diagnostic'] else 'sans absorption'}"
        for r, c in picked:
            lon, lat = to_wgs.transform(*src.xy(r, c))
            seeds.append({"lon": lon, "lat": lat, "class_name": name})

out = {"cube_job": cube_job, "unmixing_job": unmix_job, "runs": {}}
with TestClient(app) as client:
    for method in ("region_growing", "svm"):
        accepted = client.post("/api/processing/segmentation", json={
            "cube_job_id": cube_job, "seeds": seeds,
            "params": {"method": method, "margin_m": 6000, "max_pixels": 400_000}}).json()
        status = client.get(f"/api/processing/jobs/{accepted['job_id']}").json()
        assert status["state"] == "succeeded", status
        seg = json.loads((job_dir(accepted["job_id"]) / status["result"]["report"])
                         .read_text("utf-8"))
        out["runs"][method] = {
            "classes": {c["name"]: {"seeds_used": c["seeds_used"], "final_ha": c["final_area_ha"]}
                        for c in seg["classes"]},
            "threshold": seg["method"]["threshold_label"], "svm": seg.get("svm"),
            "warnings": seg["warnings"]}
        print(method, json.dumps(out["runs"][method], ensure_ascii=False, indent=1), flush=True)
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
