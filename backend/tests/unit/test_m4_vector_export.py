"""Geospatial placement, area and export read-back on small synthetic masks."""

import json
from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
import pytest
import rasterio
from pyproj import Transformer
from rasterio import Affine
from shapely.geometry import shape

from geocore.m4_segmentation import (
    export_geojson,
    export_gpkg,
    export_mask_tif,
    export_shapefile_zip,
    labels_to_geojson,
)

TRANSFORM = (10.0, 0.0, 700000.0, 0.0, -10.0, 3630000.0)   # rasterio Affine order
NAMES = ["Argile", "Phosphate"]


@pytest.fixture
def polygons():
    labels = np.zeros((10, 12), np.int16)
    labels[1:4, 2:6] = 1
    labels[5:9, 7:11] = 2
    return labels, labels_to_geojson(labels, NAMES, TRANSFORM, "EPSG:32629")


def test_vector_utm_area_placement_summary_and_properties(polygons):
    labels, fc = polygons
    assert fc["type"] == "FeatureCollection"
    assert len(fc["features"]) == 2
    first = fc["features"][0]
    expected_corner = Transformer.from_crs(32629, 4326, always_xy=True).transform(700020, 3629990)
    points = first["geometry"]["coordinates"][0]
    assert any(np.allclose(point, expected_corner, rtol=0, atol=1e-9) for point in points)
    for feature in fc["features"]:
        properties = feature["properties"]
        code = properties["code"]
        assert properties["area_ha"] == pytest.approx(np.sum(labels == code) * 0.01, rel=0.01)
        assert fc["summary"][properties["class"]]["area_ha"] == properties["area_ha"]
        assert fc["summary"][properties["class"]]["polygons"] == 1
        assert shape(feature["geometry"]).is_valid
    extra = labels_to_geojson(labels, NAMES, TRANSFORM, "EPSG:32629",
                              extra_properties={"Argile": {"mean_sam": 0.02, "code": 99}})
    assert extra["features"][0]["properties"]["mean_sam"] == 0.02
    assert extra["features"][0]["properties"]["code"] == 1


def test_vector_geographic_areas_and_filtering():
    labels = np.ones((10, 10), np.int16)
    transform = (0.0001, 0, -6.8, 0, -0.0001, 32.8)
    fc = labels_to_geojson(labels, ["P"], transform, "EPSG:4326")
    feature = fc["features"][0]
    assert shape(feature["geometry"]).bounds == pytest.approx((-6.8, 32.799, -6.799, 32.8))
    projected = gpd.GeoDataFrame.from_features(fc, crs=4326).to_crs(32629)
    assert feature["properties"]["area_ha"] == pytest.approx(projected.area.iloc[0] / 10000,
                                                              rel=0.01)
    assert 0.9 < feature["properties"]["area_ha"] < 1.2
    filtered = labels_to_geojson(labels, ["P"], transform, "EPSG:4326", min_area_m2=20000)
    assert filtered["features"] == []
    assert filtered["summary"]["P"] == {"polygons": 0, "area_ha": 0}


def test_vector_preserves_holes_disjoint_patches_and_simplifies():
    labels = np.ones((10, 10), np.int16)
    labels[3:7, 3:7] = 0
    labels[0, 0] = 2
    fc = labels_to_geojson(labels, NAMES, TRANSFORM, "EPSG:32629", simplify_m=0.1,
                           min_area_m2=101)
    assert len(fc["features"]) == 1
    polygon = shape(fc["features"][0]["geometry"])
    assert len(polygon.interiors) == 1
    assert fc["features"][0]["properties"]["area_ha"] == pytest.approx(0.83)
    assert fc["summary"]["Phosphate"]["polygons"] == 0


def test_geojson_and_gpkg_roundtrip(polygons, tmp_path):
    _, fc = polygons
    geojson = export_geojson(fc, tmp_path / "nested" / "labels.geojson")
    assert geojson == tmp_path / "nested" / "labels.geojson"
    assert json.loads(geojson.read_text(encoding="utf-8"))["summary"] == fc["summary"]
    gpkg = export_gpkg(fc, tmp_path / "labels.gpkg", layer="roches")
    for file in (geojson, gpkg):
        frame = gpd.read_file(file)
        assert len(frame) == 2
        assert frame.crs.to_epsg() == 4326
        assert set(frame["class"]) == set(NAMES)
        assert frame.area_ha.sum() == pytest.approx(0.28)


def test_shapefile_zip_contains_parts_and_opens(polygons, tmp_path):
    _, fc = polygons
    path = export_shapefile_zip(fc, tmp_path / "labels.zip")
    with ZipFile(path) as archive:
        assert {Path(name).suffix for name in archive.namelist()} == {
            ".shp", ".shx", ".dbf", ".prj", ".cpg",
        }
        assert archive.read("lithologie.cpg").decode().upper() == "UTF-8"
    frame = gpd.read_file(f"zip://{path}")
    assert set(frame["classe"]) == set(NAMES)          # short French dBASE field names
    assert all(len(c) <= 10 for c in frame.columns)
    assert frame.crs.to_epsg() == 4326
    assert frame.surf_ha.sum() == pytest.approx(0.28)
    assert not list(tmp_path.glob("m4_shapefile_*"))


def test_mask_tif_roundtrip_and_tags(polygons, tmp_path):
    labels, _ = polygons
    path = export_mask_tif(labels, NAMES, TRANSFORM, "EPSG:32629", tmp_path / "mask.tif")
    with rasterio.open(path) as dataset:
        np.testing.assert_equal(dataset.read(1), labels)
        assert dataset.dtypes == ("uint8",)
        assert dataset.nodata == 0
        assert dataset.crs.to_epsg() == 32629
        assert dataset.transform == Affine(*TRANSFORM)
        assert json.loads(dataset.tags()["class_names"]) == NAMES
    with pytest.raises(ValueError, match="255"):
        export_mask_tif(labels, [str(i) for i in range(256)], TRANSFORM, "EPSG:32629",
                        tmp_path / "too_many.tif")
    with pytest.raises(ValueError, match="codes"):
        export_mask_tif(labels * 255, NAMES, TRANSFORM, "EPSG:32629", tmp_path / "overflow.tif")


def test_empty_geojson_and_gpkg(tmp_path):
    fc = labels_to_geojson(np.zeros((3, 3), np.int16), NAMES, TRANSFORM, "EPSG:32629")
    assert fc["features"] == []
    assert fc["summary"]["Argile"]["area_ha"] == 0
    gpkg = export_gpkg(fc, tmp_path / "empty.gpkg")
    assert gpd.read_file(gpkg).empty
