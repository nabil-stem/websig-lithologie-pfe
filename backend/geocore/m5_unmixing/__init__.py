"""Module 5 — spectral unmixing of a hyperspectral cube into material abundance maps.

HySime (number of materials) → VCA (pure spectra) → FCLS (abundances ≥ 0, sum 1), then each pure
spectrum is compared with the USGS mineral library. Pure library: no FastAPI / Celery imports.
"""

from .algorithms import estimate_noise, fcls, hysime, match_endmembers, sad_deg, vca
from .library import (
    SpectralLibrary,
    continuum_removed,
    convolve,
    identify,
    load_builtin,
    load_folder,
    merge,
)
from .pipeline import ABUNDANCE_NAME, ENDMEMBERS_NAME, RMSE_NAME, unmix_cube

__all__ = [
    "ABUNDANCE_NAME", "ENDMEMBERS_NAME", "RMSE_NAME", "SpectralLibrary", "continuum_removed",
    "convolve", "estimate_noise", "fcls", "hysime", "identify", "load_builtin", "load_folder",
    "match_endmembers", "merge", "sad_deg", "unmix_cube", "vca",
]
