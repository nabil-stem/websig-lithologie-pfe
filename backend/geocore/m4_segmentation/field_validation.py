"""Field validation of a lithological map: stratified random sampling plan and accuracy assessment.

Good practice of Olofsson et al. (2014, Remote Sensing of Environment 148:42-57):
- the map classes are the sampling strata (plus « Non classé », to measure omission);
- points are drawn at random inside each stratum, away from class boundaries by more than the
  positional uncertainty (registration ≈ 20 m, ADR-003) and away from the seeds and from each
  other (spatial independence; one native 60 m EMIT pixel = one observation);
- the error matrix has map classes in rows and field (reference) classes in columns; overall,
  user's and producer's accuracies and class areas are estimated with the stratum weights
  W_i = mapped area share, with 95 % confidence intervals.
"""

from __future__ import annotations

import csv
import io
import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from pyproj import Transformer
from rasterio.transform import Affine
from scipy import ndimage
from scipy.spatial import cKDTree

from .calibration import TARGET_OVERALL_ACCURACY, wilson_ci

UNCLASSIFIED = "Non classé"
LAMBERT_NORD_MAROC = "EPSG:26191"
MAX_ATTEMPTS = 50_000


def norm(name: str) -> str:
    """Case-, accent- and spacing-insensitive class key (« Marne/Argile » == « marne / argile »)."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


# --------------------------------------------------------------------------------------------
# Sampling plan


def sample_plan(
    labels: np.ndarray, class_names: Sequence[str], transform, crs: str,
    seeds_lonlat: Sequence[tuple[float, float]] = (), *, per_class: int = 10,
    min_distance_m: float = 120.0, boundary_buffer_m: float = 30.0,
    include_unclassified: bool = True, rng_seed: int = 1, valid: np.ndarray | None = None,
) -> dict:
    """Stratified random points; returns {points, strata, warnings}. Deterministic for a seed.

    `valid` (False = nodata) keeps every stratum, « Non classé » included, inside the pixels
    that carry data: the class mask encodes both « Non classé » and nodata as 0.
    """
    a, _, c, _, e, f = transform
    res = abs(a)
    rng = np.random.default_rng(rng_seed)
    to_xy = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    to_ll = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    to_lambert = Transformer.from_crs(crs, LAMBERT_NORD_MAROC, always_xy=True)
    seeds = np.array([to_xy.transform(lon, lat) for lon, lat in seeds_lonlat]).reshape(-1, 2)
    erosion = math.ceil(boundary_buffer_m / res)
    strata = [(code, name) for code, name in enumerate(class_names, 1)]
    if include_unclassified:
        strata.append((0, UNCLASSIFIED))
    has_data = np.ones(labels.shape, bool) if valid is None else np.asarray(valid, bool)
    accepted = np.empty((0, 2))
    points, info, warnings = [], [], []
    for code, name in strata:
        mask = (labels == code) & has_data
        area_px = int(mask.sum())
        inner = ndimage.binary_erosion(mask, iterations=erosion, border_value=0) \
            if erosion else mask
        rows, cols = np.nonzero(inner)
        xs, ys = c + a * (cols + 0.5), f + e * (rows + 0.5)
        if len(seeds) and len(xs):
            dist, _ = cKDTree(seeds).query(np.column_stack([xs, ys]))
            keep = dist >= min_distance_m
            xs, ys = xs[keep], ys[keep]
        order = rng.permutation(len(xs))[:MAX_ATTEMPTS]
        chosen = 0
        for i in order:
            if chosen >= per_class:
                break
            p = np.array([xs[i], ys[i]])
            if len(accepted) and ((accepted - p) ** 2).sum(axis=1).min() < min_distance_m ** 2:
                continue
            accepted = np.vstack([accepted, p])
            lon, lat = to_ll.transform(*p)
            lx, ly = to_lambert.transform(*p)
            chosen += 1
            points.append({"id": "", "stratum": name, "lon": round(lon, 6), "lat": round(lat, 6),
                           "x_lambert": round(lx, 1), "y_lambert": round(ly, 1)})
        info.append({"name": name, "area_px": area_px,
                     "area_ha": round(area_px * res * res / 1e4, 2), "points": chosen})
        if area_px and chosen < per_class:
            warnings.append(f"« {name} » : {chosen} point(s) au lieu de {per_class} — strate trop "
                            "petite ou trop morcelée pour les distances demandées.")
    for i, p in enumerate(points, 1):
        p["id"] = f"V-{i:03d}"
    return {"points": points, "strata": info, "warnings": warnings,
            "design": {"per_class": per_class, "min_distance_m": min_distance_m,
                       "boundary_buffer_m": boundary_buffer_m,
                       "include_unclassified": include_unclassified, "seed": rng_seed,
                       "resolution_m": res}}


FIELD_COLUMNS = ["point", "classe_cartographiee", "lon", "lat", "x_lambert_26191",
                 "y_lambert_26191", "classe_observee", "certitude", "observateur", "date",
                 "remarque"]


def plan_csv(points: Sequence[dict]) -> bytes:
    """Field form (« ; », decimal comma, UTF-8 BOM) — classe_observee is filled in the field."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(FIELD_COLUMNS)
    dec = lambda v: str(v).replace(".", ",")  # noqa: E731
    for p in points:
        w.writerow([p["id"], p["stratum"], dec(p["lon"]), dec(p["lat"]), dec(p["x_lambert"]),
                    dec(p["y_lambert"]), "", "", "", "", ""])
    return buf.getvalue().encode("utf-8-sig")


def plan_gpx(points: Sequence[dict], name: str) -> bytes:
    from xml.sax.saxutils import escape

    wpts = "".join(
        f'<wpt lat="{p["lat"]:.6f}" lon="{p["lon"]:.6f}"><name>{escape(p["id"])}</name>'
        f"<desc>{escape('Classe cartographiée : ' + p['stratum'])}</desc><sym>Flag</sym></wpt>\n"
        for p in points)
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="WebSIG '
            f'lithologie" xmlns="http://www.topografix.com/GPX/1/1">\n<metadata><name>'
            f"{escape(name)}</name></metadata>\n{wpts}</gpx>\n").encode()


# --------------------------------------------------------------------------------------------
# Reading the filled form


@dataclass
class Observation:
    point: str
    lon: float
    lat: float
    observed: str
    line: int


_ALIASES = {
    "observed": ("classe observee", "classe terrain", "observe", "observation", "facies observe",
                 "lithologie observee", "reference"),
    "lon": ("lon", "longitude"), "lat": ("lat", "latitude"),
    "x": ("x lambert 26191", "x lambert", "x"), "y": ("y lambert 26191", "y lambert", "y"),
    "point": ("point", "id", "identifiant"),
}


def parse_observations(text: str) -> tuple[list[Observation], list[dict], int]:
    """Filled field form → observations, per-line errors, number of unvisited points."""
    first = text.lstrip("﻿").splitlines()[0] if text.strip() else ""
    delim = ";" if first.count(";") >= first.count(",") else ","
    reader = csv.reader(io.StringIO(text.lstrip("﻿")), delimiter=delim)
    header = [norm(h) for h in next(reader, [])]

    def col(key):
        return next((header.index(a) for a in _ALIASES[key] if a in header), None)

    i_obs, i_lon, i_lat, i_x, i_y, i_pt = (col(k) for k in ("observed", "lon", "lat", "x", "y",
                                                            "point"))
    if i_obs is None:
        raise ValueError("Colonne « classe_observee » introuvable dans le fichier")
    if (i_lon is None or i_lat is None) and (i_x is None or i_y is None):
        raise ValueError("Colonnes de coordonnées introuvables (lon/lat ou x/y Lambert)")
    lambert = Transformer.from_crs(LAMBERT_NORD_MAROC, "EPSG:4326", always_xy=True)
    out, errors, unvisited = [], [], 0
    for line, row in enumerate(reader, 2):
        if not any(cell.strip() for cell in row):
            continue
        def get(i, row=row):
            return row[i].strip() if i is not None and i < len(row) else ""

        observed = get(i_obs)
        if not observed:
            unvisited += 1
            continue
        try:
            if get(i_lon) and get(i_lat):
                lon, lat = float(get(i_lon).replace(",", ".")), float(get(i_lat).replace(",", "."))
            else:
                lon, lat = lambert.transform(float(get(i_x).replace(",", ".")),
                                             float(get(i_y).replace(",", ".")))
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError
        except ValueError:
            errors.append({"line": line, "message": "Coordonnées illisibles"})
            continue
        out.append(Observation(get(i_pt) or f"ligne {line}", lon, lat, observed, line))
    return out, errors, unvisited


# --------------------------------------------------------------------------------------------
# Accuracy assessment


def _ci(p: float | None, se: float | None) -> list[float] | None:
    if p is None or se is None:
        return None
    return [max(0.0, p - 1.96 * se), min(1.0, p + 1.96 * se)]


def assess(
    labels: np.ndarray, class_names: Sequence[str], transform, crs: str,
    observations: Sequence[Observation], valid: np.ndarray | None = None,
) -> dict:
    """Error matrix (rows = map, columns = field) and area-weighted estimates (Olofsson 2014)."""
    a, _, _, _, e, _ = transform
    pixel_ha = abs(a * e) / 1e4
    inverse = ~Affine(*transform)
    to_xy = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    map_names = list(class_names) + [UNCLASSIFIED]
    canonical = {norm(n): n for n in map_names}
    ref_names = list(map_names)
    has_data = np.ones(labels.shape, bool) if valid is None else np.asarray(valid, bool)
    pairs, outside = [], []
    for o in observations:
        col, row = inverse @ to_xy.transform(o.lon, o.lat)
        r, cc = math.floor(row), math.floor(col)
        if not (0 <= r < labels.shape[0] and 0 <= cc < labels.shape[1]) or not has_data[r, cc]:
            outside.append(o.point)
            continue
        code = int(labels[r, cc])
        mapped = class_names[code - 1] if code else UNCLASSIFIED
        ref = canonical.get(norm(o.observed), o.observed.strip())
        if ref not in ref_names:
            ref_names.append(ref)
        pairs.append((mapped, ref))
    matrix = {m: dict.fromkeys(ref_names, 0) for m in map_names}
    for m, r in pairs:
        matrix[m][r] += 1
    n = len(pairs)
    correct = sum(matrix[m].get(m, 0) for m in map_names)

    # Stratum weights from mapped areas (only strata that received points carry estimates).
    area_px = {name: int((labels == code).sum()) for code, name in enumerate(class_names, 1)}
    area_px[UNCLASSIFIED] = int(((labels == 0) & has_data).sum())
    n_row = {m: sum(matrix[m].values()) for m in map_names}
    sampled = [m for m in map_names if n_row[m] > 0]
    total_px = sum(area_px[m] for m in sampled)
    weights = {m: area_px[m] / total_px for m in sampled} if total_px else {}
    p = {m: {r: weights[m] * matrix[m][r] / n_row[m] for r in ref_names} for m in sampled}
    oa_w = sum(p[m].get(m, 0.0) for m in sampled) if sampled else None
    var_oa = 0.0
    for m in sampled:
        if n_row[m] > 1:
            u = matrix[m].get(m, 0) / n_row[m]
            var_oa += weights[m] ** 2 * u * (1 - u) / (n_row[m] - 1)
    per_class = {}
    for name in map_names:
        nm = n_row[name]
        users = matrix[name].get(name, 0) / nm if nm else None
        col_total = sum(p[m].get(name, 0.0) for m in sampled)
        producers = p[name][name] / col_total if name in p and col_total else None
        var_area = sum(weights[m] ** 2 * (matrix[m][name] / n_row[m])
                       * (1 - matrix[m][name] / n_row[m]) / (n_row[m] - 1)
                       for m in sampled if n_row[m] > 1)
        total_ha = total_px * pixel_ha
        per_class[name] = {
            "map_points": nm, "field_points": sum(matrix[m].get(name, 0) for m in map_names),
            "users_accuracy": users,
            "users_accuracy_ci95": wilson_ci(matrix[name].get(name, 0), nm),
            "producers_accuracy": producers,
            "mapped_area_ha": round(area_px[name] * pixel_ha, 2),
            "estimated_area_ha": round(col_total * total_ha, 2) if sampled else None,
            "estimated_area_ci95_ha": round(1.96 * math.sqrt(var_area) * total_ha, 2)
            if sampled else None,
        }
    warnings = []
    if outside:
        warnings.append(f"{len(outside)} point(s) hors de la zone cartographiée ou sans donnée "
                        "ignoré(s) : "
                        + ", ".join(outside[:10]))
    unknown = [r for r in ref_names if r not in map_names]
    if unknown:
        warnings.append("Classes observées absentes de la carte (comptées comme erreurs) : "
                        + ", ".join(f"« {u} »" for u in unknown))
    small = [m for m in sampled if n_row[m] < 5]
    if small:
        warnings.append("Moins de 5 points pour : " + ", ".join(f"« {m} »" for m in small)
                        + " — intervalles très larges.")
    if UNCLASSIFIED not in sampled:
        warnings.append("Aucun point dans « Non classé » : la précision du producteur ignore "
                        "les omissions hors des polygones.")
    oa = correct / n if n else None
    return {
        "n_points": n, "points_outside": outside,
        "matrix": matrix, "map_classes": map_names, "field_classes": ref_names,
        "overall_accuracy": oa, "overall_accuracy_ci95": wilson_ci(correct, n),
        "overall_accuracy_area_weighted": oa_w,
        "overall_accuracy_area_weighted_ci95": _ci(oa_w, math.sqrt(var_oa) if sampled else None),
        "per_class": per_class,
        "target": TARGET_OVERALL_ACCURACY,
        "meets_target": None if oa_w is None else bool(oa_w >= TARGET_OVERALL_ACCURACY),
        "warnings": warnings,
        "method": "Olofsson et al. 2014 — échantillonnage aléatoire stratifié, estimateurs "
                  "pondérés par les surfaces cartographiées, IC 95 %",
    }
