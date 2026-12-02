"""Module 5 routes: hyperspectral-only cube ("HSI direct") and spectral unmixing."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, status

from app.schemas.jobs import JobAccepted
from app.schemas.unmixing import HsiDirectRequest, UnmixingRequest
from app.services import jobs
from app.services.scenes import SceneNotFound, load_scene
from app.worker.tasks.m3_tasks import COG_NAME
from app.worker.tasks.m5_tasks import UNMIXING_REPORT, hsi_direct_task, unmixing_task

router = APIRouter(prefix="/api/processing", tags=["processing · M5 hyperspectral et démélange"])


@router.post("/hsi-direct", status_code=status.HTTP_202_ACCEPTED, response_model=JobAccepted)
def start_hsi_direct(req: HsiDirectRequest):
    """Cube EMIT seul (sans Sentinel-2, recalage ni fusion), utilisable par M4 et M5."""
    try:
        scene = load_scene(req.hsi_scene_id)
    except SceneNotFound:
        raise HTTPException(404, f"Scène introuvable : {req.hsi_scene_id}") from None
    if scene.kind != "hsi":
        raise HTTPException(422, f"La scène {req.hsi_scene_id} n'est pas hyperspectrale")
    job_id = jobs.submit(hsi_direct_task, "hsi_direct",
                         {"hsi_scene_id": req.hsi_scene_id, "params": req.params.model_dump()})
    return JobAccepted(job_id=job_id, kind="hsi_direct",
                       status_url=f"/api/processing/jobs/{job_id}")


@router.post("/unmixing", status_code=status.HTTP_202_ACCEPTED, response_model=JobAccepted)
def start_unmixing(req: UnmixingRequest):
    """Démélange spectral (HySime → VCA → FCLS) et minéraux candidats de la bibliothèque USGS."""
    try:
        folder = jobs.job_dir(req.cube_job_id)
    except ValueError:
        raise HTTPException(404, "Cube introuvable") from None
    if not (folder / COG_NAME).is_file():
        raise HTTPException(404, "Cube introuvable : lancez d'abord un recalage avec export COG "
                                 "ou le mode hyperspectral direct")
    job_id = jobs.submit(unmixing_task, "unmixing",
                         {"cube_job_id": req.cube_job_id, "params": req.params.model_dump()})
    return JobAccepted(job_id=job_id, kind="unmixing",
                       status_url=f"/api/processing/jobs/{job_id}")


@router.get("/unmixing/{job_id}/report")
def unmixing_report(job_id: str):
    """Spectres purs, abondance moyenne, absorption principale et minéraux candidats."""
    try:
        path = jobs.job_dir(job_id) / UNMIXING_REPORT
    except ValueError:
        raise HTTPException(404, "Tâche introuvable") from None
    if not path.is_file():
        raise HTTPException(404, "Rapport pas encore disponible")
    return json.loads(path.read_text("utf-8"))
