"""PFE 2 — Module 3 routes: launch co-registration, read the RMSE report, download outputs."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query, Response, status
from fastapi.responses import FileResponse

from app.schemas.coregistration import CoregistrationRequest
from app.schemas.jobs import JobAccepted
from app.services import jobs, tiles
from app.services.scenes import SceneNotFound, load_scene
from app.worker.tasks.m3_tasks import REPORT_NAME, coregistration_task
from geocore.m3_coregistration.mhfu import input_band_indices

router = APIRouter(prefix="/api/processing", tags=["processing · M3 recalage"])

_MEDIA = {".tif": "image/tiff", ".json": "application/json", ".csv": "text/csv",
          ".geojson": "application/geo+json", ".gpkg": "application/geopackage+sqlite3",
          ".zip": "application/zip"}


@router.post("/coregistration", status_code=status.HTTP_202_ACCEPTED, response_model=JobAccepted)
def start_coregistration(req: CoregistrationRequest):
    """Lance le recalage HSI → grille Sentinel-2 en tâche de fond."""
    scenes = {}
    for scene_id, kind in ((req.hsi_scene_id, "hsi"), (req.msi_scene_id, "msi")):
        try:
            scene = load_scene(scene_id)
        except SceneNotFound:
            raise HTTPException(404, f"Scène introuvable : {scene_id}") from None
        if scene.kind != kind:
            raise HTTPException(422, f"La scène {scene_id} n'est pas de type {kind}")
        scenes[kind] = scene
    if req.params.export_cog and req.params.sharpening == "mhfu":
        hsi, msi = scenes["hsi"], scenes["msi"]
        if hsi.sensor != "EMIT" or msi.sensor != "SENTINEL2":
            raise HTTPException(422, "MHFU-former requiert une paire EMIT et Sentinel-2.")
        try:
            input_band_indices([b.wavelength_nm for b in hsi.bands], [b.good for b in hsi.bands],
                               [b.name for b in msi.good_bands])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    job_id = jobs.submit(
        coregistration_task, "coregistration",
        {"hsi_scene_id": req.hsi_scene_id, "msi_scene_id": req.msi_scene_id,
         "params": req.params.model_dump()},
    )
    return JobAccepted(job_id=job_id, kind="coregistration",
                       status_url=f"/api/processing/jobs/{job_id}")


def _job_folder(job_id: str):
    try:
        folder = jobs.job_dir(job_id)
    except ValueError:
        raise HTTPException(404, "Tâche introuvable") from None
    if not folder.exists():
        raise HTTPException(404, "Tâche introuvable")
    return folder


@router.get("/coregistration/{job_id}/report")
def get_report(job_id: str):
    """Rapport de calage JSON (RMSE avant/après, hold-out, modèle, fenêtres, limites)."""
    path = _job_folder(job_id) / REPORT_NAME
    if not path.exists():
        raise HTTPException(404, "Rapport pas encore disponible")
    return json.loads(path.read_text("utf-8"))


@router.get("/files/{job_id}/{name}")
def download(job_id: str, name: str):
    """Téléchargement direct d'un produit de la tâche (requêtes Range acceptées)."""
    folder = _job_folder(job_id)
    path = (folder / name).resolve()
    if (path.parent != folder.resolve() or not path.is_file()
            or name == "job.json" or name.startswith(".")):
        raise HTTPException(404, "Fichier introuvable")
    return FileResponse(path, filename=name,
                        media_type=_MEDIA.get(path.suffix, "application/octet-stream"))


def _job_raster(job_id: str, name: str):
    folder = _job_folder(job_id)
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or path.suffix != ".tif" or not path.is_file():
        raise HTTPException(404, "Raster introuvable")
    return path


@router.get("/rasters/{job_id}/{name}")
def raster_metadata(job_id: str, name: str):
    """Emprise WGS84 et bandes d'un raster de la tâche (pour cadrer la carte)."""
    return tiles.raster_info(_job_raster(job_id, name))


@router.get("/tiles/{job_id}/{name}/{z}/{x}/{y}.png")
def raster_tile(job_id: str, name: str, z: int, x: int, y: int,
                bands: str = Query("1", pattern=r"^\d{1,3}(,\d{1,3}){0,2}$")):
    """Tuile XYZ PNG (EPSG:3857) ; `bands` = 1 bande (gris) ou 3 bandes (R,G,B), indices 1-based."""
    path = _job_raster(job_id, name)
    idx = tuple(int(b) for b in bands.split(","))
    if len(idx) == 2 or not 0 <= z <= 22:
        raise HTTPException(422, "Il faut 1 ou 3 bandes et 0 ≤ z ≤ 22")
    info = tiles.raster_info(path)
    if any(i < 1 or i > info["count"] for i in idx):
        raise HTTPException(422, f"Bandes valides : 1 à {info['count']}")
    return Response(tiles.tile_png(path, idx, z, x, y), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})


@router.get("/files/{job_id}")
def list_files(job_id: str):
    folder = _job_folder(job_id)
    return [
        {"name": p.name, "size_bytes": p.stat().st_size,
         "url": f"/api/processing/files/{job_id}/{p.name}"}
        for p in sorted(folder.iterdir())
        if p.is_file() and not p.name.startswith(".") and p.name not in {"job.json", "CANCELLED"}
    ]
