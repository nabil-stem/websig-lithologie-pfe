import numpy as np
import pytest

from geocore.io.clip import clip_to_polygon, validate_roi
from geocore.io.scene import RasterStack


def _stack():
    return RasterStack(data=np.ones((2, 10, 10), "float32"),
                       transform=(0.1, 0.0, 0.0, 0.0, -0.1, 1.0), crs="EPSG:4326",
                       band_names=["a", "b"], wavelengths_nm=np.array([500.0, 600.0]),
                       fwhm_nm=None, good=np.ones(2, bool), quality=None)


def test_pixels_whose_centre_is_outside_become_nodata():
    left_half = {"type": "Polygon", "coordinates": [[[0, 0], [0.5, 0], [0.5, 1], [0, 1], [0, 0]]]}
    out, kept = clip_to_polygon(_stack(), left_half)
    assert kept == pytest.approx(0.5)
    assert np.isnan(out.data[:, :, 5:]).all() and np.isfinite(out.data[:, :, :5]).all()
    assert np.isfinite(_stack().data).all()            # input untouched


def test_roi_validation_messages():
    assert validate_roi({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}) \
        == (0, 0, 1, 1)
    with pytest.raises(ValueError, match="polygone"):
        validate_roi({"type": "Point", "coordinates": [0, 0]})
    with pytest.raises(ValueError, match="auto-intersection"):
        validate_roi({"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1],
                                                          [0, 0]]]})
    with pytest.raises(ValueError, match="aucun pixel"):
        clip_to_polygon(_stack(), {"type": "Polygon", "coordinates": [[[5, 5], [6, 5], [6, 6],
                                                                       [5, 5]]]})
