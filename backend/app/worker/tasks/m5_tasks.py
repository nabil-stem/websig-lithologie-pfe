"""Module 5 Celery tasks: hyperspectral-only cube ("HSI direct") and spectral unmixing.

* ``m5.hsi_direct`` — an EMIT scene alone → the same cube products as a fusion job (COG + bands
  sidecar + colour preview), so M4 annotation, the spectral inspector and M5 work without
  Sentinel-2, recalage or fusion.
* ``m5.unmixing`` — any cube job (fusion or HSI direct) → abundance maps, endmember spectra with
  mineral candidates, reconstruction RMSE.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import numpy as np

from app.core.config import get_settings
from app.services.jobs import job_dir
from app.services.scenes import load_scene
from app.worker.celery_app import celery_app
from app.worker.tasks.m3_tasks import COG_NAME, PREVIEW_NAME, REPORT_NAME, _sub
from app.worker.tasks.progress import celery_progress
from geocore.io import read_scene
from geocore.io.preview import write_rgb_cog
from geocore.m3_coregistration.hsi_direct import reproject_to_utm, rgb_indexes, write_hsi_cube
from geocore.m3_coregistration.sharpen import bin_spectral
from geocore.m5_unmixing import load_builtin, load_folder, merge, unmix_cube

UNMIXING_REPORT = "unmixing_report.json"


@celery_app.task(bind=True, name="m5.hsi_direct")
def hsi_direct_task(self, hsi_scene_id: str, params: dict) -> dict:
    report_progress = celery_progress(self)
    settings = get_settings()
    out = job_dir(self.request.id)
    out.mkdir(parents=True, exist_ok=True)

    report_progress(0.0, "lecture", "Lecture de la scène hyperspectrale")
    scene = load_scene(hsi_scene_id)
    if scene.kind != "hsi":
        raise ValueError("Le mode hyperspectral direct demande une scène hyperspectrale (hsi)")
    hsi = read_scene(scene.model_dump(mode="json"), settings.data_dir)
    hsi_bin = int(params.get("hsi_bin", 2))
    binned = bin_spectral(hsi.data, hsi.wavelengths_nm, hsi.good, hsi.fwhm_nm, hsi_bin)
    hsi.data = None

    data, transform, crs, resolution = reproject_to_utm(
        binned.data, hsi.transform, hsi.crs, params.get("resolution_m"),
        progress=_sub(report_progress, 0.05, 0.6))
    del binned.data
    report_progress(0.6, "cog", "Écriture du cube hyperspectral (COG)")
    cube = write_hsi_cube(
        out / COG_NAME, data, transform, crs, wavelengths_nm=binned.wavelengths_nm,
        fwhm_nm=binned.fwhm_nm, band_names=list(binned.names),
        extra_metadata={"source_scene": hsi_scene_id, "hsi_bin": hsi_bin},
        progress=_sub(report_progress, 0.6, 0.9))
    rgb = np.stack([data[i] for i in rgb_indexes(binned.wavelengths_nm)]).astype("float32")
    write_rgb_cog(out / PREVIEW_NAME, rgb, transform, crs,
                  tags={"source": f"{scene.sensor} ≈ 665 / 560 / 490 nm"})

    report = {
        "job_id": self.request.id, "mode": "hsi_direct",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "inputs": {"hsi": {"scene_id": scene.scene_id, "sensor": scene.sensor,
                           "acquired_at": scene.acquired_at.isoformat()}},
        "params": params,
        "fusion": {"file": COG_NAME, "bands_file": cube.bands_json_path.name,
                   "band_count": cube.band_count, "msi_band_count": 0,
                   "hsi_band_count": cube.band_count, "width": cube.width,
                   "height": cube.height, "crs": crs, "size_bytes": cube.size_bytes,
                   "hsi_bin": hsi_bin, "resolution_m": resolution,
                   "sharpening": {"method": "none", "mode": "hsi_direct"}},
        "limitations": [
            "Cube EMIT seul, à sa résolution native (≈ 60 m) : ni recalage sur Sentinel-2 ni "
            "affinement à 10 m. Géolocalisation absolue d'EMIT (non corrigée).",
            "Le masque de végétation (NDVI) est calculé avec les bandes EMIT les plus proches de "
            "665 et 833 nm.",
        ],
    }
    (out / REPORT_NAME).write_text(json.dumps(report, indent=2, ensure_ascii=False), "utf-8")
    report_progress(1.0, "terminé", f"Cube hyperspectral {cube.width} × {cube.height} prêt")
    return {"report": REPORT_NAME, "cog": COG_NAME, "mode": "hsi_direct",
            "resolution_m": resolution, "bands": cube.band_count}


def _library():
    library = load_builtin()
    folder = get_settings().spectral_library_dir
    if folder is not None:
        library = merge(library, load_folder(folder, library.wavelengths_nm))
    return library


@celery_app.task(bind=True, name="m5.unmixing")
def unmixing_task(self, cube_job_id: str, params: dict) -> dict:
    report_progress = celery_progress(self)
    out = job_dir(self.request.id)
    out.mkdir(parents=True, exist_ok=True)
    cube_dir = job_dir(cube_job_id)
    cog = cube_dir / COG_NAME
    meta = json.loads((cube_dir / (cog.stem + "_bands.json")).read_text("utf-8"))
    result = unmix_cube(
        cog, meta, out, n_endmembers=params.get("n_endmembers"),
        max_endmembers=params.get("max_endmembers", 8),
        spectral_range=params.get("spectral_range", "full"),
        max_pixels=params.get("max_pixels", 6_000_000), seed=params.get("seed", 0),
        mineral_context=params.get("mineral_context", "all"),
        library=_library(), progress=report_progress)
    report = {"job_id": self.request.id, "cube_job_id": cube_job_id,
              "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
              "cube_mode": meta.get("sharpening", {}).get("mode", "fusion"),
              "params": params, **result.report}
    (out / UNMIXING_REPORT).write_text(json.dumps(report, indent=1, ensure_ascii=False), "utf-8")
    return {"report": UNMIXING_REPORT, "n_endmembers": result.report["n_endmembers"],
            "abundances": result.abundances_path.name, "rmse": result.rmse_path.name}
