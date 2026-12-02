"""Module 4 Celery task: seeds → spectral propagation → geological filters → polygons + exports.

Pipeline (each stage counted in the report so a geologist can see what removed what):
  window around seeds (COG, pixel budget) → NDVI exclusion (allowed mask) → region growing or
  Random Walker on HSI bands → SWIR absorption validation (ADR-001) → optional phosphate preset →
  morphological cleaning (minimum mapping unit) → vectorisation → GeoJSON / GPKG / SHP / GeoTIFF.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from pyproj import Transformer

from app.schemas.segmentation import LITHOLOGY_PRESETS
from app.services.jobs import job_dir
from app.services.segmentation_pipeline import _seed_dict, run_pipeline
from app.worker.celery_app import celery_app
from app.worker.tasks.m3_tasks import COG_NAME
from app.worker.tasks.progress import celery_progress
from geocore.m4_segmentation.export import (
    export_geojson,
    export_gpkg,
    export_mask_tif,
    export_shapefile_zip,
    export_valid_tif,
)
from geocore.m4_segmentation.seeds import Seed
from geocore.m4_segmentation.vectorize import labels_to_geojson

FILES = {"geojson": "segmentation.geojson", "gpkg": "segmentation.gpkg",
         "shp": "segmentation_shp.zip", "mask": "segmentation_mask.tif",
         "seeds": "graines.geojson", "report": "segmentation_report.json",
         "valid": "segmentation_valid.tif"}
_FALLBACK = ["#e06666", "#f6b26b", "#76a5af", "#8e7cc3", "#c27c0e", "#45818e", "#a64d79"]


def class_colors(names: list[str]) -> dict[str, str]:
    preset = {p["name"].lower(): p["color"] for p in LITHOLOGY_PRESETS}
    colors, extra = {}, iter(_FALLBACK * 10)
    for name in names:
        colors[name] = preset.get(name.lower()) or next(extra)
    return colors


@celery_app.task(bind=True, name="m4.segmentation")
def segmentation_task(self, cube_job_id: str, seeds: list[dict], params: dict) -> dict:
    report_progress = celery_progress(self)
    out = job_dir(self.request.id)
    out.mkdir(parents=True, exist_ok=True)

    report_progress(0.02, "lecture", "Lecture du cube fusionné autour des graines")
    cube_dir = job_dir(cube_job_id)
    cog = cube_dir / COG_NAME
    meta = json.loads((cube_dir / (cog.stem + "_bands.json")).read_text("utf-8"))
    seed_objs = [Seed(s["lon"], s["lat"], s["class_name"], s.get("source", "click"), s.get("id"))
                 for s in seeds]
    res = run_pipeline(cog, meta, seed_objs, params, progress=report_progress)
    labels, names, win = res.labels, res.names, res.win
    used_px, given, rejected, warnings = res.used_px, res.given, res.rejected, res.warnings
    counts, absorption, mean_sam = res.counts, res.absorption, res.mean_sam
    threshold_label, ndvi_excluded = res.threshold_label, res.ndvi_excluded
    band_mask = res.band_mask
    n_hsi = sum(1 for s in win.sources if s == "HSI")

    report_progress(0.85, "vectorisation", "Vectorisation et exports")
    colors = class_colors(names)
    fc = labels_to_geojson(
        labels, names, win.transform, win.crs, simplify_m=params["simplify_m"],
        min_area_m2=params["min_area_ha"] * 10_000,
        extra_properties={n: {"color": colors[n], "mean_sam_deg": mean_sam[n]} for n in names})
    summary = fc.pop("summary", {})
    export_geojson(fc, out / FILES["geojson"])
    export_gpkg(fc, out / FILES["gpkg"])
    export_shapefile_zip(fc, out / FILES["shp"])
    export_mask_tif(labels, names, win.transform, win.crs, out / FILES["mask"])
    _write_seeds(out / FILES["seeds"], seed_objs, used_px, rejected, win)
    if res.valid is not None:
        export_valid_tif(res.valid, win.transform, win.crs, out / FILES["valid"])

    pixel_ha = win.resolution_m ** 2 / 10_000
    classes = []
    for code, name in enumerate(names, 1):
        classes.append({
            "name": name, "code": code, "color": colors[name],
            "seeds_given": given.get(name, 0), "seeds_used": len(used_px.get(name, [])),
            "propagated_px": counts["propagated"][name],
            "after_absorption_px": counts["after_absorption"][name],
            "final_px": counts["final"][name],
            "final_area_ha": round(
                summary.get(name, {}).get("area_ha", counts["final"][name] * pixel_ha), 2),
            "polygons": summary.get(name, {}).get("polygons", 0),
            "mean_sam_deg": mean_sam[name],
        })
        if counts["final"][name] == 0:
            warnings.append(
                f"Classe « {name} » : aucun polygone après filtres — seuil trop strict ?")
    to_wgs = Transformer.from_crs(win.crs, "EPSG:4326", always_xy=True)
    a, _, c, _, e, f = win.transform
    h, w = labels.shape
    lon0, lat0 = to_wgs.transform(c, f + e * h)
    lon1, lat1 = to_wgs.transform(c + a * w, f)
    report = {
        "job_id": self.request.id, "cube_job_id": cube_job_id,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "method": {"method": params["method"], "metric": params["metric"],
                   "threshold_label": threshold_label},
        "svm": res.svm,
        "window": {"bounds_wgs84": [lon0, lat0, lon1, lat1], "resolution_m": win.resolution_m,
                   "width": w, "height": h, "overview_factor": win.overview_factor,
                   "hsi_bands_used": int(band_mask.sum()) if band_mask is not None else n_hsi,
                   "spectral_range": params["spectral_range"]},
        "classes": classes,
        "seeds_rejected": rejected,
        "excluded": {"ndvi_px": ndvi_excluded, "nodata_px": res.nodata_px,
                     "ndvi_fraction_by_threshold": res.ndvi_sensitivity},
        "absorption": absorption,
        "warnings": warnings,
        "limitations": [
            "Polygones « compatibles » avec les graines : pas une carte géologique validée.",
            "Résolution native HSI 60 m : les contours à 10 m viennent du rééchantillonnage.",
            "Seuils (SAM, NDVI, creux SWIR) à calibrer sur des affleurements connus (ADR-001).",
            "La francolite n'a pas de bande SWIR diagnostique forte : la validation repose sur la "
            "ressemblance aux graines et le contraste avec carbonates et argiles.",
        ],
        "params": params,
        "files": FILES,
    }
    (out / FILES["report"]).write_text(json.dumps(report, indent=2, ensure_ascii=False), "utf-8")
    report_progress(1.0, "terminé", "Segmentation terminée")
    return {"report": FILES["report"], "classes": {c["name"]: c["final_area_ha"] for c in classes},
            "warnings": len(warnings)}


def _write_seeds(path, seeds, used_px, rejected, win) -> None:
    rejected_keys = {(r["lon"], r["lat"], r["class_name"]) for r in rejected}
    feats = [{
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [s.lon, s.lat]},
        "properties": {**_seed_dict(s), "used": (s.lon, s.lat, s.class_name) not in rejected_keys},
    } for s in seeds]
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats},
                               ensure_ascii=False), "utf-8")
