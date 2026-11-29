"""WGS84 seed parsing and conversion to window-local pixel coordinates."""

from __future__ import annotations

import csv
import io
from dataclasses import asdict, dataclass
from math import floor, isfinite
from typing import Literal

import numpy as np
from pyproj import Transformer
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
    """Locate WGS84 points using GDAL-order transform and half-open pixel bounds.

    This coordinate-only interface cannot inspect raster nodata; propagation
    excludes nodata seeds using the supplied cube and band mask.
    """
    inverse = ~Affine.from_gdal(*transform)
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


def parse_seed_csv(text: str, default_class: str = "Phosphate") -> tuple[list[Seed], list[dict]]:
    """Parse comma/semicolon CSV, reporting French errors for individual rows."""
    text = text.lstrip("\ufeff")
    header = text.splitlines()[0] if text.strip() else ""
    delimiter = ";" if header.count(";") > header.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    fields = {field.strip().lower(): field for field in (reader.fieldnames or [])}
    aliases = {
        "lon": ("lon", "longitude", "x"),
        "lat": ("lat", "latitude", "y"),
        "class": ("class", "classe", "lithologie"),
        "id": ("id", "forage", "name"),
    }
    columns = {key: next((fields[a] for a in names if a in fields), None)
               for key, names in aliases.items()}
    if columns["lon"] is None or columns["lat"] is None:
        return [], [{"line": 1, "error": "Colonnes longitude et latitude obligatoires"}]
    seeds, errors = [], []
    for row in reader:
        line = reader.line_num
        try:
            if None in row or row[columns["lon"]] is None or row[columns["lat"]] is None:
                raise ValueError("Nombre de colonnes incorrect")
            try:
                lon = float(row[columns["lon"]].strip().replace(",", "."))
                lat = float(row[columns["lat"]].strip().replace(",", "."))
            except ValueError:
                raise ValueError("Coordonnées numériques obligatoires") from None
            if not isfinite(lon) or not isfinite(lat):
                raise ValueError("Les coordonnées doivent être finies")
            if abs(lon) > 180 or abs(lat) > 90:
                raise ValueError("Coordonnées WGS84 requises ; conversion EPSG:26191 non prise "
                                 "en charge pour les coordonnées projetées")
            name = (row.get(columns["class"]) or default_class).strip()
            if not name:
                raise ValueError("La classe ne peut pas être vide")
            identifier = (row.get(columns["id"]) or "").strip() or None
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
