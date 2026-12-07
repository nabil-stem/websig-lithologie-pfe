"""Module 4 pipeline shared by the Celery task and the calibration script (one code path).

Order: window around seeds (COG, pixel budget) → NDVI exclusion as an allowed mask → region growing
or Random Walker on HSI bands → SWIR absorption validation (ADR-001) → optional phosphate preset →
morphological cleaning (minimum mapping unit). See ADR-002.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from pyproj import Transformer

from geocore.io.cube import CubeWindow, read_cube_window
from geocore.m4_segmentation.filters import ndvi, phosphate_preset, validate_absorption
from geocore.m4_segmentation.morphology import smooth_labels
from geocore.m4_segmentation.random_walker import random_walker_segment
from geocore.m4_segmentation.region_growing import grow_regions
from geocore.m4_segmentation.seeds import Seed, seeds_to_pixels
from geocore.m4_segmentation.similarity import class_references, spectral_angle
from geocore.m4_segmentation.svm import svm_classify

SWIR_RANGE_NM = (2000.0, 2450.0)
MIN_SEEDS_PER_CLASS = 5


@dataclass
class PipelineResult:
    labels: np.ndarray
    names: list[str]
    win: CubeWindow
    used_px: dict[str, list[tuple[int, int]]]
    given: dict[str, int]
    rejected: list[dict]
    warnings: list[str]
    counts: dict[str, dict[str, int]]
    absorption: dict | None
    threshold_label: str
    ndvi_excluded: int
    nodata_px: int
    band_mask: np.ndarray | None
    mean_sam: dict[str, float | None] = field(default_factory=dict)
    ndvi_sensitivity: dict = field(default_factory=dict)
    valid: np.ndarray | None = None          # finite cube pixels (False = nodata)
    svm: dict | None = None                  # SVM training and cross-validation summary


def _seed_bounds(points: Sequence, crs: str, margin_m: float):
    to_cube = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    xs, ys = to_cube.transform([p.lon for p in points], [p.lat for p in points])
    return (min(xs) - margin_m, min(ys) - margin_m, max(xs) + margin_m, max(ys) + margin_m)


def _counts(labels: np.ndarray, names: list[str]) -> dict[str, int]:
    return {name: int((labels == code).sum()) for code, name in enumerate(names, 1)}


def _inverse(t):
    a, b, c, d, e, f = t
    return lambda x, y: ((x - c) / a, (y - f) / e)


def _seed_dict(s: Seed) -> dict:
    return {"id": s.id, "class_name": s.class_name, "lon": s.lon, "lat": s.lat, "source": s.source}


def run_pipeline(
    cog: Path, meta: dict, seed_objs: list[Seed], params: dict, *,
    progress: Callable[[float, str, str], None] = lambda *_: None,
    extent_points: Sequence = (),
) -> PipelineResult:
    """Run M4 up to the cleaned label map. `extent_points` (objects with lon/lat) only enlarge
    the processing window — the calibration script passes its validation points there."""
    warnings: list[str] = []
    # 1. Window around the seeds ------------------------------------------------------------
    progress(0.02, "lecture", "Lecture du cube fusionné autour des graines")
    hsi_bands = [b for b in meta["bands"] if b["source"] == "HSI"]
    s2 = {b["name"]: b["index"] for b in meta["bands"] if b["source"] == "Sentinel-2"}
    if not {"B04", "B08"} <= s2.keys() and hsi_bands:
        # HSI-only cube: NDVI from the hyperspectral bands closest to B04 (665) and B08 (833).
        wl_hsi = np.array([b["wavelength_nm"] for b in hsi_bands])
        red, nir = (hsi_bands[int(np.argmin(np.abs(wl_hsi - t)))] for t in (665.0, 833.0))
        if abs(red["wavelength_nm"] - 665) <= 30 and abs(nir["wavelength_nm"] - 833) <= 40:
            s2 = {"B04": red["index"], "B08": nir["index"]}
    need_ndvi = params["ndvi_exclusion"] and {"B04", "B08"} <= s2.keys()
    indexes = [b["index"] for b in hsi_bands] + ([s2["B04"], s2["B08"]] if need_ndvi else [])
    bounds = _seed_bounds(list(seed_objs) + list(extent_points), meta["crs"], params["margin_m"])
    win = read_cube_window(cog, meta, bounds, indexes, max_pixels=params["max_pixels"])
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
    progress(0.10, "contraintes", "Masque de végétation (NDVI) et données valides")
    finite = np.isfinite(cube).all(axis=0)
    allowed = finite.copy()
    ndvi_excluded = 0
    ndvi_sensitivity: dict[str, float] = {}
    if need_ndvi:
        index = ndvi(win.data[n_hsi], win.data[n_hsi + 1])
        veg = index > params["ndvi_max"]
        ndvi_excluded = int((veg & finite).sum())
        allowed &= ~veg
        # No universal NDVI threshold exists for lithological masking (ADR-003): report how much of
        # the window each common threshold would exclude, so the choice can be justified per site.
        n_valid = max(int(finite.sum()), 1)
        for t in (0.2, 0.3, 0.4):
            ndvi_sensitivity[f"{t:.1f}"] = round(float(((index > t) & finite).sum()) / n_valid, 4)
        spread = ndvi_sensitivity["0.2"] - ndvi_sensitivity["0.4"]
        if spread > 0.10:
            warnings.append(
                "Masque NDVI sensible au seuil : "
                f"{100 * ndvi_sensitivity['0.2']:.0f} % exclu à 0,2 "
                f"contre {100 * ndvi_sensitivity['0.4']:.0f} % à 0,4 — vérifier sur le terrain.")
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
    svm_summary = None
    if params["method"] == "svm":
        if len(used_px) < 2:
            raise ValueError("SVM : au moins deux classes de graines exploitables")
        progress(0.20, "apprentissage", "SVM : apprentissage et validation croisée par graine")
        labels, _prob, names, svm_report = svm_classify(
            cube, used_px, allowed=allowed, band_mask=band_mask,
            radius=params["svm_radius_px"], min_probability=params["svm_min_probability"])
        svm_summary = {k: getattr(svm_report, k) for k in (
            "examples", "seeds", "c", "gamma", "cv_folds", "cv", "notes")}
        warnings.extend(svm_report.notes)
        cv = svm_report.cv
        threshold_label = (f"probabilité ≥ {params['svm_min_probability']:.2f}"
                           + (f", exactitude estimée {100 * cv['oa']:.0f} %" if cv else ""))
    elif params["method"] == "random_walker":
        if len(used_px) < 2:
            raise ValueError("Random Walker : au moins deux classes de graines exploitables")
        progress(0.20, "propagation", "Propagation par Random Walker")
        labels, _prob, names = random_walker_segment(
            cube, used_px, n_components=params["rw_components"], beta=params["rw_beta"],
            min_probability=params["rw_min_probability"], allowed=allowed, band_mask=band_mask)
        threshold_label = f"β = {params['rw_beta']:g}"
    else:
        progress(0.20, "propagation", "Propagation par croissance de région")
        sam = params["metric"] == "sam"
        threshold = np.deg2rad(params["sam_threshold_deg"]) if sam else params["weighted_threshold"]
        threshold_label = (f"{params['sam_threshold_deg']:.1f}°" if sam
                           else f"RMS ≤ {params['weighted_threshold']:.3f}")
        coverage = params.get("sam_auto_coverage")
        if sam and coverage:
            # Site-adaptive threshold (ADR-003): a fixed angle does not transfer between basins
            # (3° labels 49 % at Khouribga but 80 % at Benguerir). Take the angle below which the
            # target fraction of valid pixels is closest to one of the class references.
            refs = class_references(cube, used_px, band_mask)
            nearest = np.nanmin(np.stack([spectral_angle(cube, refs[n], band_mask=band_mask)
                                          for n in sorted(refs)]), axis=0)
            values = nearest[allowed & np.isfinite(nearest)]
            if values.size:
                auto = float(np.clip(np.quantile(values, coverage), np.deg2rad(0.5),
                                     np.deg2rad(10.0)))
                threshold = auto
                threshold_label = (f"auto {np.degrees(auto):.2f}° ({100 * coverage:.0f} % des "
                                   "pixels proches d'une classe, avant connexité et filtres)")
        labels, names = grow_regions(
            cube, used_px, threshold=float(threshold), metric=params["metric"],
            connectivity=params["connectivity"], allowed=allowed, band_mask=band_mask)
    counts = {"propagated": _counts(labels, names)}

    # 5. SWIR absorption validation (ADR-001) + optional phosphate preset ------------------------
    progress(0.65, "validation", "Validation des creux d'absorption SWIR")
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
    progress(0.75, "nettoyage", "Lissage morphologique et unité minimale")
    min_px = int(np.ceil(params["min_area_ha"] * 10_000 / win.resolution_m ** 2))
    labels = smooth_labels(labels, opening_radius=params["opening_radius_px"],
                           closing_radius=params["closing_radius_px"], min_area_px=min_px)
    counts["final"] = _counts(labels, names)

    # 7. Per-class quality (mean SAM to the class reference) ---------------------------------
    refs = class_references(cube, used_px, band_mask)
    mean_sam: dict[str, float | None] = {}
    for code, name in enumerate(names, 1):
        sel = labels == code
        if sel.any():
            ang = spectral_angle(cube, refs[name], band_mask=band_mask)[sel]
            mean_sam[name] = round(float(np.degrees(np.nanmean(ang))), 2)
        else:
            mean_sam[name] = None

    return PipelineResult(
        labels=labels, names=names, win=win, used_px=used_px, given=given, rejected=rejected,
        warnings=warnings, counts=counts, absorption=absorption, threshold_label=threshold_label,
        ndvi_excluded=ndvi_excluded, nodata_px=int((~finite).sum()), band_mask=band_mask,
        ndvi_sensitivity=ndvi_sensitivity, valid=finite, svm=svm_summary,
        mean_sam=mean_sam)
