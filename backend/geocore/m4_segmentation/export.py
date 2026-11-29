"""Disk exports of segmentation artifacts; all file I/O stays in this module."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import geopandas as gpd
import numpy as np
import rasterio
from rasterio import Affine

from .vectorize import _validated_labels


def _destination(path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    return destination


def _frame(fc: dict) -> gpd.GeoDataFrame:
    if fc["features"]:
        return gpd.GeoDataFrame.from_features(fc["features"], crs="EPSG:4326")
    return gpd.GeoDataFrame({"class": [], "code": [], "area_ha": []}, geometry=[], crs="EPSG:4326")


# Shapefile (dBASE) field names are limited to 10 characters: use explicit short French names
# instead of letting GDAL truncate them ("mean_sam_deg" → "mean_sam_d") in the geologist's GIS.
SHAPEFILE_FIELDS = {"class": "classe", "code": "code", "area_ha": "surf_ha",
                    "mean_sam_deg": "sam_deg", "color": "couleur"}


def export_geojson(fc: dict, path) -> Path:
    destination = _destination(path)
    destination.write_text(json.dumps(fc, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    return destination


def export_gpkg(fc: dict, path, layer: str = "lithologie") -> Path:
    destination = _destination(path)
    _frame(fc).to_file(destination, layer=layer, driver="GPKG", index=False)
    return destination


def export_shapefile_zip(fc: dict, path) -> Path:
    """Write UTF-8 Shapefile parts into one ZIP, cleaning intermediate files."""
    destination = _destination(path)
    with TemporaryDirectory(prefix="m4_shapefile_", dir=destination.parent) as directory:
        shapefile = Path(directory) / "lithologie.shp"
        frame = _frame(fc).rename(columns=SHAPEFILE_FIELDS)
        frame = frame[[c for c in frame.columns if len(c) <= 10]]
        frame.to_file(shapefile, driver="ESRI Shapefile", encoding="UTF-8", index=False)
        with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
            for suffix in (".shp", ".shx", ".dbf", ".prj", ".cpg"):
                part = shapefile.with_suffix(suffix)
                archive.write(part, arcname=part.name)
    return destination


def export_valid_tif(valid, transform, crs, path) -> Path:
    """1 = pixel with data, 0 = nodata (outside the ROI polygon, EMIT gaps). The class mask uses 0
    for both « Non classé » and nodata, so field sampling needs this file to tell them apart."""
    data = np.asarray(valid, dtype=bool)
    destination = _destination(path)
    with rasterio.open(
        destination, "w", driver="GTiff", height=data.shape[0], width=data.shape[1],
        count=1, dtype="uint8", crs=crs, transform=Affine(*transform), compress="deflate",
    ) as dataset:
        dataset.write(data.astype(np.uint8), 1)
    return destination


def export_mask_tif(labels, class_names, transform, crs, path) -> Path:
    data = _validated_labels(labels, class_names)
    if len(class_names) > 255:
        raise ValueError("Le masque uint8 accepte au maximum 255 classes")
    destination = _destination(path)
    with rasterio.open(
        destination, "w", driver="GTiff", height=data.shape[0], width=data.shape[1],
        count=1, dtype="uint8", nodata=0, crs=crs, transform=Affine(*transform),
        compress="deflate",
    ) as dataset:
        dataset.write(data.astype(np.uint8), 1)
        dataset.update_tags(class_names=json.dumps(list(class_names), ensure_ascii=False))
    return destination
