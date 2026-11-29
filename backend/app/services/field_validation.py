"""Glue between a finished segmentation job and geocore's field-validation tools."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import rasterio

from app.services.jobs import job_dir
from geocore.m4_segmentation import field_validation as fv

RESULT_NAME = "validation_terrain.json"


def _segmentation(job_id: str) -> tuple[Path, dict]:
    folder = job_dir(job_id)
    path = folder / "segmentation_report.json"
    if not path.is_file():
        raise FileNotFoundError("Segmentation introuvable ou pas encore terminée")
    return folder, json.loads(path.read_text("utf-8"))


NO_VALID_MASK = ("Segmentation antérieure au masque de données valides : les pixels sans donnée "
                 "ne sont pas distingués de « Non classé ». Relancez la segmentation pour un plan "
                 "fiable.")


def _mask(folder: Path, report: dict):
    with rasterio.open(folder / report["files"]["mask"]) as src:
        labels, transform, crs = src.read(1), tuple(src.transform)[:6], str(src.crs)
    valid_path = folder / report["files"].get("valid", "segmentation_valid.tif")
    valid = None
    if valid_path.is_file():
        with rasterio.open(valid_path) as src:
            valid = src.read(1).astype(bool)
    return labels, transform, crs, valid


def plan(job_id: str, **design) -> dict:
    folder, report = _segmentation(job_id)
    labels, transform, crs, valid = _mask(folder, report)
    seeds_path = folder / report["files"]["seeds"]
    seeds = []
    if seeds_path.is_file():
        seeds = [tuple(f["geometry"]["coordinates"]) for f in
                 json.loads(seeds_path.read_text("utf-8"))["features"]]
    names = [c["name"] for c in report["classes"]]
    result = fv.sample_plan(labels, names, transform, crs, seeds, valid=valid, **design)
    if valid is None:
        result["warnings"].append(NO_VALID_MASK)
    return result


def plan_geojson(result: dict) -> dict:
    return {"type": "FeatureCollection",
            "features": [{"type": "Feature",
                          "geometry": {"type": "Point", "coordinates": [p["lon"], p["lat"]]},
                          "properties": {k: v for k, v in p.items() if k not in ("lon", "lat")}}
                         for p in result["points"]],
            "strata": result["strata"], "warnings": result["warnings"],
            "design": result["design"]}


def assess_upload(job_id: str, text: str, filename: str) -> dict:
    folder, report = _segmentation(job_id)
    labels, transform, crs, valid = _mask(folder, report)
    observations, errors, unvisited = fv.parse_observations(text)
    if not observations:
        raise ValueError("Aucune observation renseignée (colonne « classe_observee » vide)")
    names = [c["name"] for c in report["classes"]]
    result = fv.assess(labels, names, transform, crs, observations, valid=valid)
    if valid is None:
        result["warnings"].append(NO_VALID_MASK)
    result.update({
        "segmentation_job_id": job_id, "source_file": filename, "line_errors": errors,
        "unvisited_points": unvisited,
        "assessed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "observations": [asdict(o) for o in observations],
    })
    (folder / RESULT_NAME).write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    return result


def saved(job_id: str) -> dict | None:
    path = job_dir(job_id) / RESULT_NAME
    return json.loads(path.read_text("utf-8")) if path.is_file() else None
