"""Module 3 Celery task: prepared scenes → common grid → registration → fused COG + JSON report."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from app.core.config import get_settings
from app.services.jobs import job_dir
from app.services.scenes import load_scene
from app.worker.celery_app import celery_app
from app.worker.tasks.progress import ProgressCallback, celery_progress
from geocore.io import read_scene
from geocore.m3_coregistration import register_grids
from geocore.m3_coregistration.fusion import fuse_to_cog
from geocore.m3_coregistration.grid_build import build_common_grids
from geocore.m3_coregistration.preview import write_rgb_preview
from geocore.m3_coregistration.sharpen import bin_spectral

REPORT_NAME = "report.json"
COG_NAME = "fused_cube.tif"
PREVIEW_NAME = "preview_rgb.tif"


def _sub(report: ProgressCallback, start: float, end: float) -> ProgressCallback:
    """Map a geocore 0..1 progress onto [start, end] of the whole job."""
    return lambda p, step, msg="": report(start + (end - start) * float(p), step, msg)


def _write_geotiff(path: Path, array: np.ndarray, grid, description: str) -> None:
    import rasterio
    from rasterio.transform import Affine

    a, b, c, d, e, f = grid.transform
    with rasterio.open(
        path, "w", driver="GTiff", width=array.shape[1], height=array.shape[0], count=1,
        dtype="float32", crs=grid.crs, transform=Affine(a, b, c, d, e, f), nodata=np.nan,
        compress="deflate", tiled=True,
    ) as dst:
        dst.write(array.astype("float32"), 1)
        dst.set_band_description(1, description)


# Sentinel-2 L1C/L2A absolute geolocation (ESA MPC): requirement CE95 < 12.5 m without GCPs;
# with the Global Reference Image (processing baseline ≥ 04.00) ≈ 7 m CE95. ADR-003.
S2_GEOLOCATION_CE95_M = 7.0


def _absolute_accuracy(registration_report: dict) -> dict:
    """Indicative absolute accuracy of the registered HSI: S2 geolocation ⊕ hold-out residual."""
    holdout = (registration_report.get("holdout") or {}).get("holdout_residual_m")
    if holdout is None:
        return {"indicative_m": None, "reference": "Sentinel-2", "note": "hold-out indisponible"}
    return {
        "reference": "Sentinel-2 (géolocalisation GRI ≈ 7 m CE95, exigence < 12,5 m)",
        "s2_geolocation_ce95_m": S2_GEOLOCATION_CE95_M,
        "holdout_residual_m": round(holdout, 2),
        "indicative_m": round(math.hypot(S2_GEOLOCATION_CE95_M, holdout), 1),
        "note": "Indicatif (combinaison quadratique) — à confirmer par points de contrôle GPS.",
    }


@celery_app.task(bind=True, name="m3.coregistration")
def coregistration_task(self, hsi_scene_id: str, msi_scene_id: str, params: dict) -> dict:
    report_progress = celery_progress(self)
    settings = get_settings()
    out = job_dir(self.request.id)
    out.mkdir(parents=True, exist_ok=True)

    report_progress(0.0, "lecture", "Lecture des scènes préparées")
    hsi_scene, msi_scene = load_scene(hsi_scene_id), load_scene(msi_scene_id)
    if hsi_scene.kind != "hsi" or msi_scene.kind != "msi":
        raise ValueError("Il faut une scène hyperspectrale (hsi) et une scène Sentinel-2 (msi)")
    msi = read_scene(msi_scene.model_dump(mode="json"), settings.data_dir)
    hsi = read_scene(hsi_scene.model_dump(mode="json"), settings.data_dir)
    band = params.get("band", "B08")
    if band not in msi.band_names:
        raise ValueError(f"Bande {band} absente de la scène Sentinel-2")

    report_progress(0.05, "grille", "Grille commune et bandes synthétiques")
    cloud = hsi.quality if hsi.quality is not None and hsi.quality.dtype.kind == "f" else None
    co = build_common_grids(
        msi.data[msi.band_names.index(band)], msi.transform, msi.crs,
        hsi.data, hsi.transform, hsi.crs, hsi.wavelengths_nm, hsi.good,
        band=band, resolution_m=params.get("resolution_m", 60.0),
        hsi_quality=cloud,
        max_cloud_probability=params.get("max_cloud_probability", 0.5),
    )
    window = int(params.get("window_px", 128))
    result = register_grids(
        co.reference, co.moving, resolution_m=co.grid.resolution_m,
        fc=params.get("fc", 0.15), size_px=window,
        stride_px=int(params.get("stride_px") or window // 2),
        upsample=int(params.get("upsample", 100)), min_valid=params.get("min_valid", 0.95),
        r_min=params.get("r_min", 0.5), mad_k=params.get("mad_k", 3.0),
        min_gain=params.get("min_affine_gain", 0.20),
        progress=_sub(report_progress, 0.10, 0.55),
    )
    _write_geotiff(out / "reference_60m.tif", co.reference, co.grid, f"Sentinel-2 {band} 60 m")
    _write_geotiff(out / "moving_60m.tif", co.moving, co.grid, f"HSI {band} synthétique 60 m")
    _write_geotiff(out / "corrected_60m.tif", result.corrected, co.grid, "HSI recalée 60 m")
    result.measurements.to_csv(out / "windows.csv", index=False)

    if {"B04", "B03", "B02"} <= set(msi.band_names):
        write_rgb_preview(out / PREVIEW_NAME, msi.data, msi.band_names, msi.transform, msi.crs)

    fusion = None
    if params.get("export_cog", True):
        hsi_bin = int(params.get("hsi_bin", 2))
        sharpening = params.get("sharpening", "hybrid")
        if sharpening == "mhfu":
            # Inference consumes native bands and applies spectral binning to the predictions.
            if cloud is not None:
                invalid = ~np.isfinite(cloud) | (cloud > params.get("max_cloud_probability", 0.5))
                hsi.data[:, invalid] = np.nan
        else:
            binned = bin_spectral(hsi.data, hsi.wavelengths_nm, hsi.good, hsi.fwhm_nm, hsi_bin)
            hsi = replace(hsi, data=binned.data, wavelengths_nm=binned.wavelengths_nm,
                          good=np.ones(len(binned.names), dtype=bool), fwhm_nm=binned.fwhm_nm,
                          band_names=binned.names)
        fused = fuse_to_cog(
            out / COG_NAME,
            msi=msi.data, msi_transform=msi.transform, msi_crs=msi.crs,
            msi_band_names=msi.band_names, msi_wavelengths_nm=msi.wavelengths_nm,
            hsi=hsi.data, hsi_transform=hsi.transform, hsi_crs=hsi.crs,
            hsi_wavelengths_nm=hsi.wavelengths_nm, hsi_good=hsi.good, hsi_fwhm_nm=hsi.fwhm_nm,
            hsi_band_names=hsi.band_names if sharpening != "mhfu" else None,
            model=result.model, grid60=co.grid, progress=_sub(report_progress, 0.55, 0.98),
            sharpening=sharpening, mhfu_hsi_bin=hsi_bin,
        )
        fusion = {
            "file": fused.path.name, "bands_file": fused.bands_json_path.name,
            "band_count": fused.band_count, "msi_band_count": fused.msi_band_count,
            "hsi_band_count": fused.hsi_band_count, "width": fused.width,
            "height": fused.height, "crs": fused.crs, "size_bytes": fused.size_bytes,
            "hsi_bin": hsi_bin, "sharpening": fused.sharpening, "backend": fused.backend,
        }
        if sharpening == "mhfu":
            result.report["limitations"].append(
                "MHFU-former a été entraîné sur une paire EMIT/Sentinel-2 de Benguerir. "
                "La fidélité des signatures minérales doit être évaluée sur chaque site."
            )

    report = {
        "job_id": self.request.id,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "inputs": {
            "hsi": {"scene_id": hsi_scene.scene_id, "sensor": hsi_scene.sensor,
                    "acquired_at": hsi_scene.acquired_at.isoformat()},
            "msi": {"scene_id": msi_scene.scene_id, "sensor": msi_scene.sensor,
                    "acquired_at": msi_scene.acquired_at.isoformat()},
            "time_gap_hours": round(
                abs((hsi_scene.acquired_at - msi_scene.acquired_at).total_seconds()) / 3600, 3),
            "synthetic_band": {"name": band, "hsi_bands_used": len(co.hsi_bands_used)},
            "clear_fraction": round(co.clear_fraction, 4),
        },
        "params": params,
        **result.report,
        "fusion": fusion,
        "absolute_accuracy": _absolute_accuracy(result.report),
    }
    (out / REPORT_NAME).write_text(json.dumps(report, indent=2, ensure_ascii=False), "utf-8")
    report_progress(1.0, "terminé", "Recalage terminé")

    rmse = result.report["rmse"]
    return {
        "report": REPORT_NAME,
        "cog": fusion["file"] if fusion else None,
        "model": result.report["model"]["kind"],
        "shift_at_center": result.report["shift_at_center"],
        "rmse_before_m": rmse["before_m"],
        "rmse_after_m": rmse["after_m"],
        "holdout_residual_m": (result.report["holdout"] or {}).get("holdout_residual_m"),
    }
