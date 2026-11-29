"""Raster polygons with projected area accounting and RFC 7946 coordinates.

GDAL transform convention follows the prior PRJ-16 vectorisation helper;
polygon extraction uses rasterio cell edges, preserving holes and cell areas.
"""

from __future__ import annotations

import numpy as np
from pyproj import CRS, Transformer
from rasterio import Affine
from rasterio.features import shapes
from shapely import transform as transform_geometry
from shapely.geometry import mapping, shape

from .seeds import Transform


def _validated_labels(labels, class_names) -> np.ndarray:
    data = np.asarray(labels)
    if data.ndim != 2 or not np.issubdtype(data.dtype, np.integer):
        raise ValueError("Une carte entière de labels 2D est requise")
    if np.any(data < 0) or np.any(data > len(class_names)):
        raise ValueError("Les codes des labels ne correspondent pas aux classes")
    return data


def labels_to_geojson(
    labels,
    class_names,
    transform: Transform,
    crs: str,
    *,
    simplify_m: float = 0.0,
    min_area_m2: float = 0.0,
    extra_properties: dict[str, dict] | None = None,
) -> dict:
    """Simplify/filter in a projected CRS, then return WGS84 GeoJSON polygons.

    Geographic inputs use the window centre's local UTM zone. Projected inputs
    retain their CRS, converting metres and square metres to native units.
    Reserved class/code/area properties always describe the actual polygon.
    """
    data = _validated_labels(labels, class_names)
    if (not np.isfinite(simplify_m) or not np.isfinite(min_area_m2)
            or min(simplify_m, min_area_m2) < 0):
        raise ValueError("Simplification et surface minimale doivent être positives ou nulles")
    source = CRS.from_user_input(crs)
    affine = Affine(*transform)  # project-wide rasterio Affine order (a, b, c, d, e, f)
    metric = source
    if source.is_geographic:
        x, y = affine @ (data.shape[1] / 2, data.shape[0] / 2)
        lon, lat = Transformer.from_crs(source, "EPSG:4326", always_xy=True).transform(x, y)
        zone = min(60, max(1, int((lon + 180) // 6) + 1))
        metric = CRS.from_epsg((32600 if lat >= 0 else 32700) + zone)
    if not metric.is_projected:
        raise ValueError("Un CRS géographique ou projeté est requis")
    unit_m = metric.axis_info[0].unit_conversion_factor
    to_metric = Transformer.from_crs(source, metric, always_xy=True).transform
    to_wgs84 = Transformer.from_crs(metric, "EPSG:4326", always_xy=True).transform
    features = []
    summary = {name: {"polygons": 0, "area_ha": 0.0} for name in class_names}
    for geometry, value in shapes(data.astype(np.int32), mask=data > 0, transform=affine):
        polygon = transform_geometry(shape(geometry), lambda xy: np.column_stack(to_metric(*xy.T)))
        if simplify_m:
            polygon = polygon.simplify(simplify_m / unit_m, preserve_topology=True)
        area_m2 = polygon.area * unit_m ** 2
        if polygon.is_empty or area_m2 < min_area_m2:
            continue
        code = int(value)
        name = class_names[code - 1]
        area_ha = float(area_m2 / 10_000)
        properties = {**(extra_properties or {}).get(name, {}),
                      "class": name, "code": code, "area_ha": area_ha}
        wgs84 = transform_geometry(polygon, lambda xy: np.column_stack(to_wgs84(*xy.T)))
        features.append({"type": "Feature", "properties": properties, "geometry": mapping(wgs84)})
        summary[name]["polygons"] += 1
        summary[name]["area_ha"] += area_ha
    return {"type": "FeatureCollection", "features": features, "summary": summary}
