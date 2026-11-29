"""PFE 2 — Module 4 spectral inspector: one pixel's full spectrum from a fused COG."""

from __future__ import annotations

import json

import numpy as np
import rasterio
from fastapi import APIRouter, HTTPException, Query
from pyproj import Transformer
from rasterio.windows import Window

from app.services import jobs
from app.worker.tasks.m3_tasks import COG_NAME

router = APIRouter(prefix="/api/processing", tags=["processing · M4 annotation"])


def _cube_paths(job_id: str):
    try:
        folder = jobs.job_dir(job_id)
    except ValueError:
        raise HTTPException(404, "Tâche introuvable") from None
    cog = folder / COG_NAME
    sidecar = folder / (cog.stem + "_bands.json")
    if not cog.is_file() or not sidecar.is_file():
        raise HTTPException(404, "Aucun tenseur fusionné pour cette tâche")
    return cog, json.loads(sidecar.read_text("utf-8"))


@router.get("/spectrum")
def pixel_spectrum(
    cube: str = Query(..., description="Identifiant de la tâche de recalage (tenseur fusionné)"),
    lon: float = Query(..., ge=-180, le=180),
    lat: float = Query(..., ge=-90, le=90),
):
    """Profil spectral VNIR/SWIR du pixel (lecture d'une fenêtre 1×1, entrelacement PIXEL)."""
    cog, meta = _cube_paths(cube)
    with rasterio.open(cog) as src:
        x, y = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True).transform(lon, lat)
        row, col = src.index(x, y)
        if not (0 <= row < src.height and 0 <= col < src.width):
            raise HTTPException(422, "Point hors de l'emprise du tenseur fusionné")
        raw = src.read(window=Window(col, row, 1, 1))[:, 0, 0]
    scale, nodata = float(meta["scale"]), meta["nodata"]
    bands = []
    for band, value in zip(meta["bands"], raw, strict=True):
        valid = int(value) != nodata
        bands.append({
            "index": band["index"], "name": band["name"], "source": band["source"],
            "wavelength_nm": band["wavelength_nm"], "fwhm_nm": band["fwhm_nm"],
            "reflectance": round(float(value) / scale, 5) if valid else None,
        })
    hsi = [b for b in bands if b["source"] == "HSI"]
    return {
        "cube": cube, "lon": lon, "lat": lat, "x": float(x), "y": float(y),
        "row": int(row), "col": int(col), "crs": meta["crs"],
        "sentinel2": [b for b in bands if b["source"] == "Sentinel-2"],
        "hsi": hsi,
        "valid": bool(np.any([b["reflectance"] is not None for b in hsi])),
    }
