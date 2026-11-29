"""Offline seed parsing, physical gates and class-safe morphology tests."""

import numpy as np
import pytest
from pyproj import Transformer

from geocore.m4_segmentation import (
    Seed,
    band_depth_stack,
    ndvi,
    ndvi_exclusion,
    parse_seed_csv,
    phosphate_preset,
    seeds_to_pixels,
    smooth_labels,
    validate_absorption,
)


@pytest.mark.parametrize("headers", ["longitude,latitude,classe,forage",
                                     "lon,lat,class,id", "x,y,lithologie,name"])
def test_csv_headers_and_ids(headers):
    seeds, errors = parse_seed_csv(headers + "\n-6.8,32.8,Marne,F01\n")
    assert not errors
    assert seeds == [Seed(-6.8, 32.8, "Marne", "csv", "F01")]


def test_csv_semicolon_decimal_comma_bom_and_row_errors():
    text = ("\ufeff Longitude ; Latitude ; Classe ; Name \n"
            "-6,8;32,8;Phosphate;A\n"
            "abc;32;P;B\n500000;3600000;P;C\nnan;32;P;D\n"
            "-7;33;;E\n-7;33;P;F;unexpected\n-7\n")
    seeds, errors = parse_seed_csv(text)
    assert len(seeds) == 2
    assert seeds[0].lon == -6.8
    assert seeds[1].class_name == "Phosphate"
    assert [error["line"] for error in errors] == [3, 4, 5, 7, 8]
    assert "EPSG:26191" in errors[1]["error"]


def test_csv_default_class_missing_columns_and_quoted_decimal_comma():
    seeds, errors = parse_seed_csv('lon,lat\n"-6,8","32,8"\n', default_class="Calcaire")
    assert not errors
    assert seeds == [Seed(-6.8, 32.8, "Calcaire", "csv")]
    assert parse_seed_csv("lon\n-6\n")[1][0]["line"] == 1
    assert parse_seed_csv("")[1]


def test_seeds_to_pixels_projected_and_boundaries():
    transform = (10, 0, 700000, 0, -10, 3630000)
    lon, lat = Transformer.from_crs(32629, 4326, always_xy=True).transform(700025, 3629985)
    pixels, rejected = seeds_to_pixels([Seed(lon, lat, "P"), Seed(0, 0, "P")],
                                       transform, "EPSG:32629", (5, 5))
    assert pixels == {"P": [(1, 2)]}
    assert rejected[0]["reason"] == "outside"
    geographic = (0.01, 0, -7, 0, -0.01, 33)
    pixels, rejected = seeds_to_pixels(
        [Seed(-7, 33, "A"), Seed(-7, 33, "A"), Seed(-6.9, 32.95, "A"),
         Seed(-6.95, 32.9, "A"), Seed(float("nan"), 33, "A")],
        geographic, "EPSG:4326", (10, 10),
    )
    assert pixels == {"A": [(0, 0)]}
    assert len(rejected) == 3


@pytest.fixture
def absorption_scene():
    wavelengths = np.arange(700, 2411, 5, dtype=float)
    cube = np.full((len(wavelengths), 4, 8), 0.5)
    profile = np.exp(-((wavelengths - 2330) / 8) ** 2)
    cube[:, :, :4] *= (1 - 0.02 * profile)[:, None, None]
    cube[:, :, 4:] *= (1 - 0.25 * profile)[:, None, None]
    return cube, wavelengths


def test_absorption_relative_gate_and_stats(absorption_scene):
    cube, wavelengths = absorption_scene
    original = cube.copy()
    labels = np.ones((4, 8), np.int16)
    filtered, stats = validate_absorption(labels, ["P"], cube, wavelengths,
                                          {"P": [(1, 1), (2, 2)]})
    assert np.all(filtered[:, :4] == 1)
    assert not filtered[:, 4:].any()
    assert stats["skipped_keys"] == []
    assert stats["P"]["co3_2330"]["removed"] == 16
    assert stats["P"]["co3_2330"]["kept"] == 16
    assert stats["P"]["co3_2330"]["median"] == pytest.approx(0.02)
    assert stats["P"]["co3_2330"]["mad"] == 0
    np.testing.assert_equal(cube, original)
    assert np.all(labels == 1)


def test_absorption_robust_mad_scaling(absorption_scene):
    cube, wavelengths = absorption_scene
    profile = np.exp(-((wavelengths - 2330) / 8) ** 2)
    for col, depth in enumerate([0.01, 0.02, 0.03, 0.06, 0.07]):
        cube[:, 0, col] = 0.5 * (1 - depth * profile)
    labels = np.ones((4, 8), np.int16)
    filtered, stats = validate_absorption(
        labels, ["P"], cube, wavelengths, {"P": [(0, 0), (0, 1), (0, 2)]},
        keys=("co3_2330",), mad_floor=0,
    )
    assert stats["P"]["co3_2330"]["mad"] == pytest.approx(0.01)
    assert filtered[0, 3] == 1  # 0.04 < 3 * 1.4826 * 0.01
    assert filtered[0, 4] == 0


def test_absorption_missing_windows_nan_pixels_and_nan_seeds(absorption_scene):
    cube, wavelengths = absorption_scene
    selected = wavelengths >= 2100
    cube[:, 0, 0] = np.nan
    labels = np.ones((4, 8), np.int16)
    filtered, stats = validate_absorption(labels, ["P"], cube[selected], wavelengths[selected],
                                          {"P": [(1, 1)]})
    assert stats["skipped_keys"] == ["fe3_900"]
    assert filtered[0, 0] == 0
    filtered, stats = validate_absorption(labels, ["P"], cube, wavelengths,
                                          {"P": [(0, 0)]}, keys=("co3_2330",))
    assert not filtered.any()
    assert stats["P"]["co3_2330"]["median"] is None
    assert stats["P"]["co3_2330"]["removed"] == labels.size


def test_absorption_rejects_extrapolation_and_msi_only():
    cube = np.ones((4, 2, 2))
    assert not band_depth_stack(cube, [2120, 2205, 2250, 2330], ["co3_2330"])
    assert not band_depth_stack(cube[:2], [1610, 2190], ["aloh_2205", "co3_2330"])
    # Globally bad centre bands make a feature unavailable.
    cube = np.ones((3, 2, 2))
    cube[1] = np.nan
    assert not band_depth_stack(cube, [2250, 2330, 2400], ["co3_2330"])


def test_optional_phosphate_preset(absorption_scene):
    cube, wavelengths = absorption_scene
    allowed = phosphate_preset(cube, wavelengths)
    assert allowed[:, :4].all()
    assert not allowed[:, 4:].any()
    assert phosphate_preset(cube, wavelengths, t_co3=0.3).all()
    assert not phosphate_preset(cube[:2], wavelengths[:2]).any()


def test_ndvi_masks_vegetation_and_invalid():
    red = np.full((6, 6), 0.2)
    nir = np.full((6, 6), 0.25)
    nir[2:4, 2:4] = 0.8
    red[0, 0] = np.nan
    red[0, 1] = nir[0, 1] = 0
    values = ndvi(red, nir)
    allowed = ndvi_exclusion(red, nir)
    assert allowed[5, 5]
    assert not allowed[2:4, 2:4].any()
    assert not allowed[0, :2].any()
    assert np.isnan(values[0, :2]).all()


def test_morphology_specks_holes_and_protected_ownership():
    labels = np.zeros((20, 24), np.int16)
    labels[2:12, 2:12] = 1
    labels[5:7, 5:7] = 0
    labels[8:10, 8:10] = 2  # Small second class inside the first's hole.
    labels[2:12, 14:22] = 2
    labels[16, 16] = 1
    original = labels.copy()
    smoothed = smooth_labels(labels, opening_radius=0, closing_radius=0, min_area_px=5)
    assert not smoothed[16, 16]
    assert np.all(smoothed[5:7, 5:7] == 1)
    assert np.all(smoothed[8:10, 8:10] == 0)
    assert np.all((smoothed == 0) | (labels == 0) | (smoothed == labels))
    np.testing.assert_equal(labels, original)


def test_morphology_open_close_and_no_fill():
    labels = np.zeros((20, 20), np.int16)
    labels[2:18, 2:18] = 1
    labels[8:10, 8:10] = 0
    labels[1, 10] = 1
    opened = smooth_labels(labels, opening_radius=1, closing_radius=0,
                            min_area_px=0, fill_holes=False)
    assert not opened[8:10, 8:10].any()
    closed = smooth_labels(labels, opening_radius=0, closing_radius=2,
                            min_area_px=0, fill_holes=False)
    assert closed[8:10, 8:10].all()
    assert not smooth_labels(np.zeros_like(labels)).any()


def test_csv_lambert_nord_maroc_ocp_style():
    """Drill holes as OCP geologists receive them: Merchich / Lambert Nord Maroc, ';', ','."""
    from pyproj import Transformer as _T

    to_lambert = _T.from_crs("EPSG:4326", "EPSG:26191", always_xy=True)
    x, y = to_lambert.transform(-6.906, 32.881)      # Khouribga
    # Sanity check against the projection's definition (FE 500 km, FN 300 km, origin 33.3°N 5.4°W).
    assert 340_000 < x < 380_000 and 235_000 < y < 275_000
    text = (
        "Sondage;X;Y;Faciès\n"
        f"KH-001;{x:.2f};{y:.2f};Phosphate\n".replace(".", ",")
        + "KH-002;12;32;Calcaire\n"          # degrees in a Lambert file → explicit error
        + "KH-003;abc;250000;Marne\n"
    )
    seeds, errors = parse_seed_csv(text, crs="EPSG:26191")
    assert len(seeds) == 1 and seeds[0].id == "KH-001" and seeds[0].class_name == "Phosphate"
    assert seeds[0].source == "csv"
    assert abs(seeds[0].lon + 6.906) < 1e-6 and abs(seeds[0].lat - 32.881) < 1e-6
    assert [e["line"] for e in errors] == [3, 4]
    assert "WGS 84" in errors[0]["error"]


def test_csv_wgs84_rejects_projected_and_unknown_crs():
    seeds, errors = parse_seed_csv("x,y\n359000,254000\n")
    assert not seeds and "Lambert Nord Maroc" in errors[0]["error"]
    seeds, errors = parse_seed_csv("x,y\n1,2\n", crs="EPSG:999999")
    assert not seeds and "inconnu" in errors[0]["error"]
    seeds, errors = parse_seed_csv("lon,lat\n-6.9,32.8\n", default_class="Silex")
    assert seeds[0].class_name == "Silex" and seeds[0].id is None
