"""Module 4 Celery task: seeds → spectral propagation → geological filters → polygons + exports.

Pipeline (each stage counted in the report so a geologist can see what removed what):
  window around seeds (COG, pixel budget) → NDVI exclusion (allowed mask) → region growing or
  Random Walker on HSI bands → SWIR absorption validation (ADR-001) → optional phosphate preset →
  morphological cleaning (minimum mapping unit) → vectorisation → GeoJSON / GPKG / SHP / GeoTIFF.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import numpy as np
from pyproj import Transformer

from app.schemas.segmentation import LITHOLOGY_PRESETS
from app.services.jobs import job_dir
from app.worker.celery_app import celery_app
from app.worker.tasks.m3_tasks import COG_NAME
from app.worker.tasks.progress import celery_progress
from geocore.io.cube import read_cube_window
from geocore.m4_segmentation.export import (
    export_geojson,
    export_gpkg,
    export_mask_tif,
    export_shapefile_zip,
)
from geocore.m4_segmentation.filters import ndvi, phosphate_preset, validate_absorption
from geocore.m4_segmentation.morphology import smooth_labels
from geocore.m4_segmentation.random_walker import random_walker_segment
from geocore.m4_segmentation.region_growing import grow_regions
from geocore.m4_segmentation.seeds import Seed, seeds_to_pixels
from geocore.m4_segmentation.similarity import class_references, spectral_angle
from geocore.m4_segmentation.vectorize import labels_to_geojson

FILES = {"geojson": "segmentation.geojson", "gpkg": "segmentation.gpkg",
         "shp": "segmentation_shp.zip", "mask": "segmentation_mask.tif",
         "seeds": "graines.geojson", "report": "segmentation_report.json"}
_FALLBACK = ["#e06666", "#f6b26b", "#76a5af", "#8e7cc3", "#c27c0e", "#45818e", "#a64d79"]
SWIR_RANGE_NM = (2000.0, 2450.0)
MIN_SEEDS_PER_CLASS = 5


def class_colors(names: list[str]) -> dict[str, str]:
    preset = {p["name"].lower(): p["color"] for p in LITHOLOGY_PRESETS}
    colors, extra = {}, iter(_FALLBACK * 10)
    for name in names:
        colors[name] = preset.get(name.lower()) or next(extra)
    return colors


def _seed_bounds(seeds: list[Seed], crs: str, margin_m: float):
    to_cube = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    xs, ys = to_cube.transform([s.lon for s in seeds], [s.lat for s in seeds])
    return (min(xs) - margin_m, min(ys) - margin_m, max(xs) + margin_m, max(ys) + margin_m)


@celery_app.task(bind=True, name="m4.segmentation")
def segmentation_task(self, cube_job_id: str, seeds: list[dict], params: dict) -> dict:
    report_progress = celery_progress(self)
    out = job_dir(self.request.id)
    out.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []

    # 1. Window around the seeds ------------------------------------------------------------
    report_progress(0.02, "lecture", "Lecture du cube fusionné autour des graines")
    cube_dir = job_dir(cube_job_id)
    cog = cube_dir / COG_NAME
    meta = json.loads((cube_dir / (cog.stem + "_bands.json")).read_text("utf-8"))
    seed_objs = [Seed(s["lon"], s["lat"], s["class_name"], s.get("source", "click"), s.get("id"))
                 for s in seeds]
    hsi_bands = [b for b in meta["bands"] if b["source"] == "HSI"]
    s2 = {b["name"]: b["index"] for b in meta["bands"] if b["source"] == "Sentinel-2"}
    need_ndvi = params["ndvi_exclusion"] and {"B04", "B08"} <= s2.keys()
    indexes = [b["index"] for b in hsi_bands] + ([s2["B04"], s2["B08"]] if need_ndvi else [])
    win = read_cube_window(cog, meta, _seed_bounds(seed_objs, meta["crs"], params["margin_m"]),
                           indexes, max_pixels=params["max_pixels"])
    n_hsi = len(hsi_bands)
    cube, wl = win.data[:n_hsi], win.wavelengths_nm[:n_hsi]
    if win.overview_factor > 1:
        warnings.append(
            f"Zone large : calcul à {win.resolution_m:.0f} m (aperçu ×{win.overview_factor}) pour "
            "tenir le budget mémoire. Réduisez la marge ou rapprochez les graines pour 10 m.")
    band_mask = None
    if params["spectral_range"] == "swir":
        band_mask = (wl >= SWIR_RANGE_NM[0]) & (wl <= SWIR_RANGE_NM[1])
        if band_mask.sum() < 5:
            raise ValueError("Pas assez de bandes SWIR valides dans le cube")

    # 2. Allowed mask: valid HSI pixels, NDVI exclusion -------------------------------------------
    report_progress(0.10, "contraintes", "Masque de végétation (NDVI) et données valides")
    finite = np.isfinite(cube).all(axis=0)
    allowed = finite.copy()
    ndvi_excluded = 0
    if need_ndvi:
        veg = ndvi(win.data[n_hsi], win.data[n_hsi + 1]) > params["ndvi_max"]
        ndvi_excluded = int((veg & finite).sum())
        allowed &= ~veg
    elif params["ndvi_exclusion"]:
        warnings.append("NDVI indisponible (bandes B04/B08 absentes du cube) : exclusion ignorée")

    # 3. Seeds → pixels; reject outside / nodata / vegetated seeds with a reason -------------------
    px, rejected = seeds_to_pixels(seed_objs, win.transform, win.crs, allowed.shape)
    rejected = [{**r, "reason": "hors de la zone du cube"} for r in rejected]
    given = {}
    for s in seed_objs:
        given[s.class_name] = given.get(s.class_name, 0) + 1
    to_cube = Transformer.from_crs("EPSG:4326", win.crs, always_xy=True)
    inv = _inverse(win.transform)
    used_px: dict[str, list[tuple[int, int]]] = {}
    for s in seed_objs:
        x, y = to_cube.transform(s.lon, s.lat)
        col, row = inv(x, y)
        r, c = int(np.floor(row)), int(np.floor(col))
        if (r, c) not in px.get(s.class_name, []):
            continue
        if not finite[r, c]:
            rejected.append({**_seed_dict(s), "reason": "pas de données HSI (hors trace / nuage)"})
        elif not allowed[r, c]:
            reason = f"végétation (NDVI > {params['ndvi_max']})"
            rejected.append({**_seed_dict(s), "reason": reason})
        elif (r, c) not in used_px.setdefault(s.class_name, []):
            used_px[s.class_name].append((r, c))
    used_px = {k: v for k, v in used_px.items() if v}
    for name in given:
        n = len(used_px.get(name, []))
        if n == 0:
            warnings.append(f"Classe « {name} » ignorée : aucune graine exploitable")
        elif n < MIN_SEEDS_PER_CLASS:
            warnings.append(f"Classe « {name} » : {n} graine(s) seulement — ≥ "
                            f"{MIN_SEEDS_PER_CLASS} recommandées pour une validation SWIR robuste")
    if not used_px:
        raise ValueError("Aucune graine exploitable (hors cube, sans données ou en végétation)")

    # 4. Propagation ------------------------------------------------------------------------
    report_progress(0.20, "propagation", "Propagation spectrale depuis les graines")
    if params["method"] == "random_walker":
        if len(used_px) < 2:
            raise ValueError("Random Walker : au moins deux classes de graines exploitables")
        labels, _prob, names = random_walker_segment(
            cube, used_px, n_components=params["rw_components"], beta=params["rw_beta"],
            min_probability=params["rw_min_probability"], allowed=allowed, band_mask=band_mask)
        threshold_label = f"β = {params['rw_beta']:g}"
    else:
        sam = params["metric"] == "sam"
        threshold = np.deg2rad(params["sam_threshold_deg"]) if sam else params["weighted_threshold"]
        labels, names = grow_regions(
            cube, used_px, threshold=float(threshold), metric=params["metric"],
            connectivity=params["connectivity"], allowed=allowed, band_mask=band_mask)
        threshold_label = (f"{params['sam_threshold_deg']:.1f}°" if sam
                           else f"RMS ≤ {params['weighted_threshold']:.3f}")
    counts = {"propagated": _counts(labels, names)}

    # 5. SWIR absorption validation (ADR-001) + optional phosphate preset ------------------------
    report_progress(0.65, "validation", "Validation des creux d'absorption SWIR")
    absorption = None
    if params["absorption_validation"]:
        labels, absorption = validate_absorption(
            labels, names, cube, wl, used_px, keys=tuple(params["absorption_keys"]),
            k_mad=params["absorption_k_mad"], mad_floor=params["absorption_mad_floor"])
        if absorption.get("skipped_keys"):
            warnings.append("Creux non évaluables (bandes absentes) : "
                            + ", ".join(absorption["skipped_keys"]))
    if params["phosphate_preset"]:
        ok = phosphate_preset(cube, wl)
        for code, name in enumerate(names, 1):
            if name.lower().startswith("phosphate"):
                labels[(labels == code) & ~ok] = 0
    counts["after_absorption"] = _counts(labels, names)

    # 6. Morphological cleaning with a minimum mapping unit ---------------------------------
    report_progress(0.75, "nettoyage", "Lissage morphologique et unité minimale")
    min_px = int(np.ceil(params["min_area_ha"] * 10_000 / win.resolution_m ** 2))
    labels = smooth_labels(labels, opening_radius=params["opening_radius_px"],
                           closing_radius=params["closing_radius_px"], min_area_px=min_px)
    counts["final"] = _counts(labels, names)

    # 7. Per-class quality (mean SAM to the class reference) and vectorisation ---------------------
    report_progress(0.85, "vectorisation", "Vectorisation et exports")
    refs = class_references(cube, used_px, band_mask)
    colors = class_colors(names)
    mean_sam: dict[str, float | None] = {}
    for code, name in enumerate(names, 1):
        sel = labels == code
        if sel.any():
            ang = spectral_angle(cube, refs[name], band_mask=band_mask)[sel]
            mean_sam[name] = round(float(np.degrees(np.nanmean(ang))), 2)
        else:
            mean_sam[name] = None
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
        "window": {"bounds_wgs84": [lon0, lat0, lon1, lat1], "resolution_m": win.resolution_m,
                   "width": w, "height": h, "overview_factor": win.overview_factor,
                   "hsi_bands_used": int(band_mask.sum()) if band_mask is not None else n_hsi,
                   "spectral_range": params["spectral_range"]},
        "classes": classes,
        "seeds_rejected": rejected,
        "excluded": {"ndvi_px": ndvi_excluded, "nodata_px": int((~finite).sum())},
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


def _counts(labels: np.ndarray, names: list[str]) -> dict[str, int]:
    return {name: int((labels == code).sum()) for code, name in enumerate(names, 1)}


def _inverse(t):
    a, b, c, d, e, f = t
    return lambda x, y: ((x - c) / a, (y - f) / e)


def _seed_dict(s: Seed) -> dict:
    return {"id": s.id, "class_name": s.class_name, "lon": s.lon, "lat": s.lat, "source": s.source}


def _write_seeds(path, seeds, used_px, rejected, win) -> None:
    rejected_keys = {(r["lon"], r["lat"], r["class_name"]) for r in rejected}
    feats = [{
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [s.lon, s.lat]},
        "properties": {**_seed_dict(s), "used": (s.lon, s.lat, s.class_name) not in rejected_keys},
    } for s in seeds]
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats},
                               ensure_ascii=False), "utf-8")
