"""Loaders for the public hyperspectral benchmarks in lab/data (shared by C2, C3 and C4).

Every loader returns a :class:`Scene` with a band-last cube (rows, cols, bands) in float64, the band
centre wavelengths in nm and, when the dataset has one, the label map (0 = unlabelled).

Wavelengths are not stored in the ``*_corrected.mat`` files: they are rebuilt from the sensor grid.
AVIRIS is approximated by 224 channels evenly spaced over 400–2500 nm (true spacing ≈ 9.4–10 nm,
error < 10 nm, well below the 30–180 nm width of the Sentinel-2 bands simulated from it), then the
water-absorption channels removed by each "corrected" product are dropped. ROSIS (Pavia) is 103
channels over 430–860 nm. Sources: gokriznastic/HybridSN, BehnoodRasti/HySUPP, BehnoodRasti/MiSiCNet
(GitHub mirrors of the EHU / AVIRIS products; the EHU site refuses automated downloads).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import scipy.io as sio

DATA = Path(__file__).resolve().parents[1] / "data"
AVIRIS_WL = np.linspace(400.0, 2500.0, 224)


def _drop(one_based_ranges: list[tuple[int, int]], total: int = 224) -> np.ndarray:
    keep = np.ones(total, dtype=bool)
    for start, end in one_based_ranges:
        keep[start - 1:end] = False
    return keep


# Channels removed by the standard "corrected" products (1-based, inclusive).
# Indian Pines is distributed with 220 channels (not 224): its removed channels index that grid.
INDIAN_WL = np.linspace(400.0, 2500.0, 220)
INDIAN_KEEP = _drop([(104, 108), (150, 163), (220, 220)], total=220)   # 200 bands
SALINAS_KEEP = _drop([(108, 112), (154, 167), (224, 224)])    # 204 bands
CUPRITE_KEEP = _drop([(1, 2), (104, 113), (148, 167), (221, 224)])   # 188 bands


@dataclass
class Scene:
    name: str
    cube: np.ndarray            # (rows, cols, bands) float64
    wavelengths_nm: np.ndarray  # (bands,)
    labels: np.ndarray | None   # (rows, cols) int, 0 = unlabelled
    sensor: str
    has_swir: bool


def _mat(name: str, key: str) -> np.ndarray:
    return sio.loadmat(DATA / name)[key]


def _scale(cube: np.ndarray) -> np.ndarray:
    """Integer DN products → [0, ~1] by the global 99.9th percentile (relative reflectance)."""
    cube = cube.astype(np.float64)
    return cube / np.percentile(cube, 99.9)


def indian_pines() -> Scene:
    cube = _scale(_mat("Indian_pines_corrected.mat", "indian_pines_corrected"))
    assert cube.shape[-1] == INDIAN_KEEP.sum()
    return Scene("Indian Pines", cube, INDIAN_WL[INDIAN_KEEP],
                 _mat("Indian_pines_gt.mat", "indian_pines_gt").astype(int), "AVIRIS", True)


def salinas() -> Scene:
    cube = _scale(_mat("Salinas_corrected.mat", "salinas_corrected"))
    assert cube.shape[-1] == SALINAS_KEEP.sum()
    return Scene("Salinas", cube, AVIRIS_WL[SALINAS_KEEP],
                 _mat("Salinas_gt.mat", "salinas_gt").astype(int), "AVIRIS", True)


def pavia_university() -> Scene:
    cube = _scale(_mat("PaviaU.mat", "paviaU"))
    return Scene("Pavia University", cube, np.linspace(430.0, 860.0, cube.shape[-1]),
                 _mat("PaviaU_gt.mat", "paviaU_gt").astype(int), "ROSIS", False)


def cuprite() -> tuple[Scene, np.ndarray]:
    """Cuprite (AVIRIS, mineral district) and the USGS library resampled to its 188 bands."""
    raw = sio.loadmat(DATA / "Cuprite.mat")
    rows, cols = int(raw["H"].item()), int(raw["W"].item())
    y = raw["Y"]                                          # (bands, pixels), row-major order
    # Row-major: neighbouring pixels correlate at 0.95 along rows AND columns; the column-major
    # reading used first scrambled the columns (lag-1 correlation 0.13) — found by the C2 agent.
    cube = y.T.reshape(rows, cols, -1).astype(np.float64)
    assert cube.shape[-1] == CUPRITE_KEEP.sum()
    library = raw["D"].astype(np.float64)                 # (bands, 498 USGS spectra)
    return Scene("Cuprite", cube, AVIRIS_WL[CUPRITE_KEEP], None, "AVIRIS", True), library


def samson() -> tuple[Scene, np.ndarray, np.ndarray]:
    """Samson (95 × 95, 156 bands 401–889 nm) with reference endmembers and abundances."""
    folder = DATA / "Samson"
    cube = sio.loadmat(folder / "Y_clean.mat")["Y_clean"].astype(np.float64)
    endmembers = sio.loadmat(folder / "E.mat")["E"].astype(np.float64)        # (bands, 3)
    abundances = sio.loadmat(folder / "A_true.mat")["A_true"].astype(np.float64)  # (r, c, 3)
    wl = np.linspace(401.0, 889.0, cube.shape[-1])
    return Scene("Samson", cube, wl, None, "SAMSON", False), endmembers, abundances


def dc1() -> tuple[Scene, np.ndarray, np.ndarray]:
    """Simulated DC1 (75 × 75, 224 bands, 5 USGS minerals) with true endmembers and abundances."""
    raw = sio.loadmat(DATA / "DC1.mat")
    rows, cols = int(raw["H"].item()), int(raw["W"].item())
    y = raw["Y"]
    # Same row-major convention as Cuprite (same toolbox, HySUPP); image and abundances are read
    # identically, so the unmixing metrics never depended on it.
    cube = y.T.reshape(rows, cols, -1).astype(np.float64)
    abundances = raw["A"].T.reshape(rows, cols, -1).astype(np.float64)
    return (Scene("DC1", cube, AVIRIS_WL.copy(), None, "simulated", True),
            raw["E"].astype(np.float64), abundances)


CLASSIFICATION = {"indian_pines": indian_pines, "salinas": salinas, "pavia_university": pavia_university}
