"""WGS84 seed parsing and conversion to window-local pixel coordinates."""

from __future__ import annotations

import csv
import io
from dataclasses import asdict, dataclass
from math import floor, isfinite
from typing import Literal

import numpy as np
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError
from rasterio import Affine

Transform = tuple[float, float, float, float, float, float]
SeedsByClass = dict[str, list[tuple[int, int]]]


@dataclass(frozen=True)
class Seed:
    lon: float
    lat: float
    class_name: str
    source: Literal["click", "csv"] = "click"
    id: str | None = None


def seeds_to_pixels(
    seeds: list[Seed], transform: Transform, crs: str, shape: tuple[int, int]
) -> tuple[SeedsByClass, list[dict]]:
    """Locate WGS84 points; `transform` is rasterio Affine order (a, b, c, d, e, f).

    This coordinate-only interface cannot inspect raster nodata; propagation
    excludes nodata seeds using the supplied cube and band mask.
    """
    inverse = ~Affine(*transform)
    projector = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    pixels: SeedsByClass = {}
    rejected = []
    for seed in seeds:
        if (not isfinite(seed.lon) or not isfinite(seed.lat)
                or not -180 <= seed.lon <= 180 or not -90 <= seed.lat <= 90):
            rejected.append({**asdict(seed), "reason": "outside"})
            continue
        x, y = projector.transform(seed.lon, seed.lat)
        col, row = inverse @ (x, y)
        if not isfinite(row) or not isfinite(col):
            rejected.append({**asdict(seed), "reason": "outside"})
        elif not (0 <= row < shape[0] and 0 <= col < shape[1]):
            rejected.append({**asdict(seed), "reason": "outside"})
        else:
            position = (floor(row), floor(col))
            positions = pixels.setdefault(seed.class_name, [])
            if position not in positions:
                positions.append(position)
    return pixels, rejected


# Coordinate systems a Moroccan geologist is likely to receive drill-hole lists in.
SEED_CSV_CRS: dict[str, str] = {
    "EPSG:4326": "WGS 84 (longitude, latitude en degrés)",
    "EPSG:26191": "Merchich / Lambert Nord Maroc (X, Y en mètres) — référentiel OCP usuel",
    "EPSG:26192": "Merchich / Lambert Sud Maroc (X, Y en mètres)",
    "EPSG:32629": "WGS 84 / UTM 29N (X, Y en mètres) — grille Sentinel-2",
}

_ALIASES = {
    "x": ("lon", "longitude", "x", "est", "easting", "x_m", "xcoord"),
    "y": ("lat", "latitude", "y", "nord", "northing", "y_m", "ycoord"),
    "class": ("class", "classe", "lithologie", "lithology", "litho", "facies", "faciès", "couche"),
    "id": ("id", "forage", "sondage", "hole", "hole_id", "name", "nom"),
}


def parse_seed_csv(
    text: str, default_class: str = "Phosphate", crs: str = "EPSG:4326",
) -> tuple[list[Seed], list[dict]]:
    """Parse a drill-hole / seed CSV (comma or semicolon, decimal comma), French row errors.

    `crs` is the coordinate system of the file. Projected systems such as Lambert Nord Maroc
    (EPSG:26191, Merchich datum) are converted to WGS 84 with pyproj; the datum shift is
    accurate to a few metres, below the 10 m pixel of the fused cube.
    """
    try:
        source_crs = CRS.from_user_input(crs)
    except CRSError:
        return [], [{"line": 0, "error": f"Système de coordonnées inconnu : {crs}"}]
    geographic = source_crs.is_geographic
    to_wgs84 = None if geographic else Transformer.from_crs(source_crs, "EPSG:4326", always_xy=True)
    text = text.lstrip("﻿")
    header = text.splitlines()[0] if text.strip() else ""
    delimiter = ";" if header.count(";") > header.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    fields = {field.strip().lower(): field for field in (reader.fieldnames or [])}
    columns = {key: next((fields[a] for a in names if a in fields), None)
               for key, names in _ALIASES.items()}
    if columns["x"] is None or columns["y"] is None:
        expected = "longitude/latitude" if geographic else "X/Y (ou Est/Nord)"
        return [], [{"line": 1, "error": f"Colonnes {expected} obligatoires"}]
    seeds, errors = [], []
    for row in reader:
        line = reader.line_num
        try:
            if None in row or row[columns["x"]] is None or row[columns["y"]] is None:
                raise ValueError("Nombre de colonnes incorrect")
            try:
                x = float(row[columns["x"]].strip().replace(" ", "").replace(",", "."))
                y = float(row[columns["y"]].strip().replace(" ", "").replace(",", "."))
            except ValueError:
                raise ValueError("Coordonnées numériques obligatoires") from None
            if not isfinite(x) or not isfinite(y):
                raise ValueError("Les coordonnées doivent être finies")
            if geographic:
                if abs(x) > 180 or abs(y) > 90:
                    raise ValueError("Coordonnées projetées détectées : choisissez le système "
                                     "du fichier (ex. Lambert Nord Maroc EPSG:26191)")
                lon, lat = x, y
            else:
                if abs(x) <= 180 and abs(y) <= 90:
                    raise ValueError("Coordonnées en degrés détectées : "
                                     "choisissez WGS 84 (EPSG:4326)")
                lon, lat = to_wgs84.transform(x, y)
                if not (isfinite(lon) and isfinite(lat) and abs(lon) <= 180 and abs(lat) <= 90):
                    raise ValueError("Conversion vers WGS 84 impossible pour ce point")
            raw_class = row.get(columns["class"]) if columns["class"] else None
            name = (raw_class or default_class).strip()
            if not name:
                raise ValueError("La classe ne peut pas être vide")
            raw_id = row.get(columns["id"]) if columns["id"] else None
            identifier = (raw_id or "").strip() or None
            seeds.append(Seed(lon, lat, name, "csv", identifier))
        except ValueError as error:
            errors.append({"line": line, "error": str(error)})
    return seeds, errors


def _seed_markers(seeds: SeedsByClass, valid: np.ndarray) -> tuple[np.ndarray, list[str]]:
    """Ignore outside/nodata seeds; reject conflicting anchors and empty classes."""
    names = sorted(seeds)
    if len(names) > np.iinfo(np.int16).max:
        raise ValueError("Trop de classes pour les labels int16")
    markers = np.zeros(valid.shape, dtype=np.int16)
    for code, name in enumerate(names, 1):
        for row, col in seeds[name]:
            if not (0 <= row < valid.shape[0] and 0 <= col < valid.shape[1]):
                continue
            if not valid[row, col]:
                continue
            if markers[row, col] not in (0, code):
                raise ValueError("Plusieurs classes de graines occupent le même pixel")
            markers[row, col] = code
        if not np.any(markers == code):
            raise ValueError(f"Aucune graine valide pour la classe {name}")
    return markers, names
