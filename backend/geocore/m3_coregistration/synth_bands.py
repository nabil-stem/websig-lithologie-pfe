"""FWHM-averaged synthetic Sentinel-2B bands from a band-first HSI cube."""

import numpy as np

# Centres and B04/B08 widths ported from Phosphate_Detection_/src/recalage.py.
# Other FWHM widths: ESA SNAP Sentinel2Overview spectral-band table:
# https://step.esa.int/main/wp-content/help/versions/13.0.0/snap-toolboxes/
# eu.esa.opt.opttbx.s2msi.reader/Sentinel2Overview.html
S2_BANDS: dict[str, tuple[float, float, int]] = {
    "B02": (492.1, 66.0, 10),
    "B03": (559.0, 36.0, 10),
    "B04": (664.9, 31.0, 10),
    "B08": (832.9, 106.0, 10),
    "B05": (703.8, 16.0, 20),
    "B06": (739.1, 15.0, 20),
    "B07": (779.7, 20.0, 20),
    "B8A": (864.0, 22.0, 20),
    "B11": (1610.4, 94.0, 20),
    "B12": (2185.7, 185.0, 20),
}


def synthesize_band(
    cube: np.ndarray,
    wavelengths_nm: np.ndarray,
    center_nm: float,
    width_nm: float,
    good: np.ndarray | None = None,
) -> np.ndarray:
    """Average only good bands inside the inclusive FWHM; all-NaN pixels stay NaN."""
    cube = np.asarray(cube)
    wavelengths_nm = np.asarray(wavelengths_nm)
    if cube.ndim != 3 or wavelengths_nm.shape != (cube.shape[0],):
        raise ValueError("cube must be (bands, rows, cols) with one wavelength per band")
    if not np.isfinite(center_nm) or not np.isfinite(width_nm) or width_nm <= 0:
        raise ValueError("center_nm must be finite and width_nm finite and positive")
    selected = np.abs(wavelengths_nm - center_nm) <= width_nm / 2
    if good is not None:
        good = np.asarray(good, dtype=bool)
        if good.shape != wavelengths_nm.shape:
            raise ValueError("good must have one flag per band")
        selected &= good
    if not selected.any():
        raise ValueError("no good bands inside the requested FWHM")
    bands = np.asarray(cube[selected], dtype=float)
    counts = np.sum(~np.isnan(bands), axis=0)
    return np.divide(
        np.nansum(bands, axis=0), counts,
        out=np.full(cube.shape[1:], np.nan), where=counts > 0,
    )
