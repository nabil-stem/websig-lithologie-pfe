"""PFE 2 — Module 4 routes: seed import, semi-automatic segmentation, results."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import HTMLResponse, RedirectResponse

from app.schemas.jobs import JobAccepted
from app.schemas.segmentation import (
    LITHOLOGY_PRESETS,
    ReportRequest,
    SeedCsvResult,
    SeedIn,
    SegmentationRequest,
)
from app.services import field_validation, jobs
from app.services.report_builder import HTML_NAME
from app.worker.tasks.m3_tasks import COG_NAME
from app.worker.tasks.m4_tasks import FILES, segmentation_task
from app.worker.tasks.report_tasks import report_task
from geocore.m4_segmentation import field_validation as fv
from geocore.m4_segmentation.seeds import SEED_CSV_CRS, parse_seed_csv

router = APIRouter(prefix="/api/processing", tags=["processing · M4 annotation"])
MAX_CSV_BYTES = 5 * 1024 * 1024


@router.get("/segmentation/presets")
def presets():
    """Lithologies de la série d'Ouled Abdoun et systèmes de coordonnées acceptés pour les CSV."""
    return {"lithologies": LITHOLOGY_PRESETS, "csv_crs": SEED_CSV_CRS}


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:   # Excel on Windows often saves CP-1252
        return raw.decode("cp1252", errors="replace")


@router.post("/seeds/csv", response_model=SeedCsvResult)
async def import_seed_csv(
    file: UploadFile = File(..., description="CSV de forages / points d'ancrage"),
    crs: str = Form("EPSG:4326"),
    default_class: str = Form("Phosphate"),
):
    """CSV (`,`/`;`, virgule décimale) en WGS 84 ou Lambert Nord Maroc ; erreurs par ligne."""
    raw = await file.read(MAX_CSV_BYTES + 1)
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(413, "Fichier trop volumineux (5 Mo maximum)")
    text = _decode(raw)
    default = default_class.strip() or "Phosphate"
    seeds, errors = parse_seed_csv(text, default_class=default, crs=crs)
    rows = max(0, len([line for line in text.splitlines() if line.strip()]) - 1)
    return SeedCsvResult(
        seeds=[SeedIn(lon=s.lon, lat=s.lat, class_name=s.class_name, source="csv", id=s.id)
               for s in seeds],
        errors=errors, crs=crs, rows_read=rows)


@router.post("/segmentation", status_code=status.HTTP_202_ACCEPTED, response_model=JobAccepted)
def start_segmentation(req: SegmentationRequest):
    """Propagation spectrale semi-automatique depuis les graines (tâche de fond)."""
    try:
        cube_dir = jobs.job_dir(req.cube_job_id)
    except ValueError:
        raise HTTPException(404, "Cube introuvable") from None
    if not (cube_dir / COG_NAME).is_file():
        raise HTTPException(404, "Ce recalage n'a pas produit de tenseur fusionné (COG)")
    job_id = jobs.submit(segmentation_task, "segmentation", {
        "cube_job_id": req.cube_job_id,
        "seeds": [s.model_dump() for s in req.seeds],
        "params": req.params.model_dump(),
    })
    return JobAccepted(job_id=job_id, kind="segmentation",
                       status_url=f"/api/processing/jobs/{job_id}")


def _result(job_id: str, key: str):
    try:
        path = jobs.job_dir(job_id) / FILES[key]
    except ValueError:
        raise HTTPException(404, "Tâche introuvable") from None
    if not path.is_file():
        raise HTTPException(404, "Résultat pas encore disponible")
    return json.loads(path.read_text("utf-8"))


@router.get("/segmentation/{job_id}/report")
def segmentation_report(job_id: str):
    return _result(job_id, "report")


@router.get("/segmentation/{job_id}/geojson")
def segmentation_geojson(job_id: str):
    """Polygones EPSG:4326 : classe, code, couleur, surface (ha), SAM moyen (°)."""
    return _result(job_id, "geojson")


@router.get("/segmentation/{job_id}/export")
def segmentation_export(job_id: str, format: str = "gpkg"):
    keys = {"geojson": "geojson", "gpkg": "gpkg", "shp": "shp", "tif": "mask", "seeds": "seeds"}
    if format not in keys:
        raise HTTPException(422, "Formats : geojson, gpkg, shp, tif, seeds")
    url = f"/api/processing/files/{job_id}/{FILES[keys[format]]}"
    return RedirectResponse(url, status_code=307)


@router.post("/segmentation/{job_id}/rapport", status_code=status.HTTP_202_ACCEPTED,
             response_model=JobAccepted)
def start_report(job_id: str, req: ReportRequest):
    """Rapport géologique (HTML imprimable + dossier ZIP : figures PNG/SVG, CSV, couches SIG)."""
    _result(job_id, "report")   # 404 unless the segmentation finished
    report_id = jobs.submit(report_task, "report",
                            {"segmentation_job_id": job_id, **req.model_dump()})
    return JobAccepted(job_id=report_id, kind="report",
                       status_url=f"/api/processing/jobs/{report_id}")


# The report embeds only escaped text and data: URIs; forbid scripts and remote loads anyway.
REPORT_CSP = ("default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
              "base-uri 'none'; form-action 'none'; frame-ancestors 'self'")


@router.get("/rapports/{job_id}", response_class=HTMLResponse)
def view_report(job_id: str):
    """Rapport HTML affiché dans le navigateur (Imprimer → PDF)."""
    try:
        path = jobs.job_dir(job_id) / HTML_NAME
    except ValueError:
        raise HTTPException(404, "Rapport introuvable") from None
    if not path.is_file():
        raise HTTPException(404, "Rapport pas encore disponible")
    return HTMLResponse(path.read_text("utf-8"), headers={
        "Content-Security-Policy": REPORT_CSP, "Cache-Control": "no-cache"})


# --- Validation de terrain (Olofsson et al. 2014) ------------------------------------------


@router.get("/segmentation/{job_id}/validation-plan")
def validation_plan(
    job_id: str,
    per_class: int = Query(10, ge=3, le=100, description="Points par strate (classe)"),
    min_distance_m: float = Query(120.0, ge=0, le=5000,
                                  description="Distance minimale entre points et aux graines"),
    boundary_buffer_m: float = Query(30.0, ge=0, le=500,
                                     description="Distance minimale aux limites de classe"),
    include_unclassified: bool = Query(True, description="Échantillonner aussi « Non classé »"),
    seed: int = Query(1, ge=0, le=1_000_000, description="Graine aléatoire (plan reproductible)"),
    format: Literal["geojson", "csv", "gpx"] = "geojson",
):
    """Plan d'échantillonnage aléatoire stratifié pour la vérification sur le terrain."""
    try:
        result = field_validation.plan(
            job_id, per_class=per_class, min_distance_m=min_distance_m,
            boundary_buffer_m=boundary_buffer_m, include_unclassified=include_unclassified,
            rng_seed=seed)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Segmentation introuvable ou pas encore terminée") from None
    if format == "geojson":
        return field_validation.plan_geojson(result)
    name = f"plan_validation_{job_id[:8]}"
    body, media = ((fv.plan_csv(result["points"]), "text/csv; charset=utf-8") if format == "csv"
                   else (fv.plan_gpx(result["points"], name), "application/gpx+xml"))
    return Response(body, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{name}.{format}"'})


@router.post("/segmentation/{job_id}/validation")
async def upload_validation(job_id: str, file: UploadFile = File(
        ..., description="Fiche de terrain remplie (CSV, colonne classe_observee)")):
    """Matrice d'erreur et précisions pondérées par les surfaces, à partir des observations."""
    raw = await file.read(MAX_CSV_BYTES + 1)
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(413, "Fichier trop volumineux (5 Mo maximum)")
    text = _decode(raw)
    try:
        return field_validation.assess_upload(job_id, text, file.filename or "terrain.csv")
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/segmentation/{job_id}/validation")
def get_validation(job_id: str):
    try:
        result = field_validation.saved(job_id)
    except ValueError:
        result = None
    if result is None:
        raise HTTPException(404, "Aucune validation de terrain enregistrée")
    return result
