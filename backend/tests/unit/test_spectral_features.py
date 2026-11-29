import numpy as np
import pytest
from pydantic import ValidationError

from app.schemas.scene import SceneProduct
from geocore.m4_segmentation.spectral_features import FEATURES, band_depth

WL = np.arange(2000.0, 2500.0, 7.4)


def _gaussian_dip(center, depth, width=25.0, base=0.4):
    return base * (1 - depth * np.exp(-0.5 * ((WL - center) / width) ** 2))


def test_flat_spectrum_has_zero_depth():
    flat = np.full(WL.size, 0.35)
    for key in ("aloh_2205", "co3_2330", "cfa_2150"):
        assert band_depth(WL, flat, FEATURES[key]) == pytest.approx(0.0, abs=1e-9)


def test_dolomite_like_dip_is_measured_and_shifted_minimum_captured():
    dolomite = _gaussian_dip(2320, 0.25)
    calcite = _gaussian_dip(2340, 0.25)
    for spec in (dolomite, calcite):
        assert band_depth(WL, spec, FEATURES["co3_2330"]) == pytest.approx(0.25, abs=0.03)
    # A carbonate dip must not register as a clay feature.
    assert band_depth(WL, dolomite, FEATURES["aloh_2205"]) < 0.02


def test_vectorised_over_image_and_nan_bands():
    cube = np.stack([_gaussian_dip(2205, 0.1), np.full(WL.size, 0.3)])[None]  # (1, 2, B)
    cube[..., 3] = np.nan
    d = band_depth(WL, cube, FEATURES["aloh_2205"])
    assert d.shape == (1, 2)
    assert d[0, 0] == pytest.approx(0.1, abs=0.02)
    assert d[0, 1] == pytest.approx(0.0, abs=1e-9)


def test_scene_contract_rejects_duplicate_bands_and_s2_as_hsi():
    base = dict(scene_id="s", sensor="EMIT", kind="hsi", acquired_at="2022-08-19T00:00:00Z",
                roi_geojson={}, crs="EPSG:4326", raster_path="x.tif")
    band = {"index": 1, "name": "b", "wavelength_nm": 500}
    with pytest.raises(ValidationError):
        SceneProduct(**base, bands=[band, band])
    with pytest.raises(ValidationError):
        SceneProduct(**{**base, "sensor": "SENTINEL2"}, bands=[band])
