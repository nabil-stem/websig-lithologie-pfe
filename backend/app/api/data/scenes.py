"""PFE 1 routes (`/api/data/...`): sites, catalogue search, acquisition, scene library."""

from __future__ import annotations

import json
import logging
import re
import shutil

import requests
from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import ValidationError

from app.core.config import get_settings
from app.schemas.acquisition import AcquireRequest, SearchRequest
from app.schemas.jobs import JobAccepted
from app.schemas.scene import SceneProduct
from app.services import catalog, jobs, tiles
from app.services.sites import load_sites
from app.worker.tasks.m1_tasks import acquire_task
from geocore.io.scene import PREVIEW_NAME

router = APIRouter(prefix="/api/data", tags=["data (PFE 1)"])
log = logging.getLogger(__name__)
_SCENE_ID = re.compile(r"^[A-Za-z0-9_.\-]+$")


@router.get("/sites")
def sites():
    """Sites d'étude préconfigurés (bassins d'Ouled Abdoun et de Gantour)."""
    return [{"id": k, **v} for k, v in load_sites().items()]


@router.get("/credentials/status")
def credentials_status():
    """Indique si un accès NASA Earthdata est configuré côté serveur (jamais la valeur)."""
    return {"earthdata": catalog.earthdata_status()}


@router.post("/search")
def search(req: SearchRequest):
    """Granules EMIT (NASA CMR) + scènes Sentinel-2 L2A (STAC) + paires recommandées."""
    try:
        return catalog.search(
            req.bbox, req.date_from.isoformat(), req.date_to.isoformat(), max_cloud=req.max_cloud,
            sensors=req.sensors, min_emit_coverage=req.min_emit_coverage,
            s2_window_days=req.s2_window_days, s2_max_window_days=req.s2_max_window_days)
    except requests.RequestException as exc:
        log.warning("Catalogue indisponible : %s", exc)
        detail = "Catalogue distant indisponible, réessayez dans un instant"
        raise HTTPException(502, detail) from exc


@router.post("/acquire", status_code=status.HTTP_202_ACCEPTED, response_model=JobAccepted)
def acquire(req: AcquireRequest):
    """Acquisition + préparation en tâche de fond (S2 fenêtré, EMIT téléchargé et vérifié)."""
    if req.emit_id and catalog.earthdata_status() == "missing":
        raise HTTPException(422, "EMIT nécessite un jeton NASA Earthdata configuré sur le serveur "
                                 "(WEBSIG_EARTHDATA_TOKEN dans .env, voir docs/EXPLOITATION.md). "
                                 "Sentinel-2 seul reste possible.")
    job_id = jobs.submit(acquire_task, "acquisition", {
        "label": req.label, "bbox": list(req.bbox), "emit_id": req.emit_id, "s2_ids": req.s2_ids,
        "roi": req.roi, "s2_composite": req.s2_composite})
    return JobAccepted(job_id=job_id, kind="acquisition",
                       status_url=f"/api/processing/jobs/{job_id}")


@router.get("/scenes", response_model=list[SceneProduct])
def list_scenes():
    """Scènes préparées disponibles (`data/interim/*/manifest.json`)."""
    scenes: list[SceneProduct] = []
    for manifest in sorted(get_settings().interim_dir.glob("*/manifest.json")):
        try:
            scenes.append(SceneProduct.model_validate(json.loads(manifest.read_text("utf-8"))))
        except (ValidationError, json.JSONDecodeError) as exc:
            log.warning("Manifest ignoré %s : %s", manifest, exc)
    return scenes


def _scene_dir(scene_id: str):
    if not _SCENE_ID.match(scene_id) or scene_id in {".", ".."}:
        raise HTTPException(404, "Scène introuvable")
    folder = get_settings().interim_dir / scene_id
    if not (folder / "manifest.json").is_file():
        raise HTTPException(404, "Scène introuvable")
    return folder


@router.delete("/scenes/{scene_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_scene(scene_id: str):
    shutil.rmtree(_scene_dir(scene_id))


@router.get("/scenes/{scene_id}/info")
def scene_info(scene_id: str):
    return tiles.raster_info(_scene_dir(scene_id) / "reflectance.tif")


@router.get("/scenes/{scene_id}/tiles/{z}/{x}/{y}.png")
def scene_tile(scene_id: str, z: int, x: int, y: int,
               bands: str = Query("1", pattern=r"^\d{1,3}(,\d{1,3}){0,2}$")):
    folder = _scene_dir(scene_id)
    path = folder / "reflectance.tif"
    idx = tuple(int(b) for b in bands.split(","))
    info = tiles.raster_info(path)
    if len(idx) == 2 or not 0 <= z <= 22 or any(i < 1 or i > info["count"] for i in idx):
        raise HTTPException(422, f"1 ou 3 bandes entre 1 et {info['count']}, 0 ≤ z ≤ 22")
    # Fast path: the light uint8 preview COG when it shows exactly the requested bands.
    preview = folder / PREVIEW_NAME
    if len(idx) == 3 and preview.is_file() and tiles.preview_source_bands(preview) == idx:
        path, idx = preview, (1, 2, 3)
    return Response(tiles.tile_png(path, idx, z, x, y), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})
