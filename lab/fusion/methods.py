"""Fusion methods under test, all called as ``fuse(pair) -> (H, W, B) float64``.

- ``bilinear``: the application's "bilinear" mode (no Sentinel-2 detail), baseline.
- ``hybrid``: the application's "hybrid" mode, called exactly like ``fuse_to_cog`` does it:
  ``fit_hybrid`` on the HSI and the Sentinel-2 block mean at 60 m, then for every 10 m pixel the
  bilinear sample of the HSI (``map_coordinates``, order 1, pixel-centre convention) times
  ``block_factors(...).factor(band)``. Only difference: edges are clamped (``mode="nearest"``)
  instead of NaN, so that every method is scored on the same full image.
- ``hybrid_gauss``: LAB VARIANT, not in the app — the hybrid with a Gaussian 60 m low-pass of
  Sentinel-2 (FWHM = R, the library MTF-GLP's fixed filter) instead of the block mean.
- ``sfim``, ``gsa``, ``mtf_glp``, ``cnmf``, ``hysure``, ``mapsmm``, ``fuse``: the vendored MIT
  library ``third_party/hif`` with the defaults of its ``hyperspectral_image_fusion.py``
  (SFIM mode 3 = NNLS synthetic pan; GLP mode 1 = best-correlated band; HySure 200 iterations;
  FUSE 0 iterations). The library's ``glp`` *is* MTF-GLP: its low-pass is a Gaussian with
  FWHM = R (MTF gain 0.41 at Nyquist) — reported as ``mtf_glp``.
- ``glp``: generic (non-MTF) GLP for comparison — same code path as the library's GLP, but the
  low-pass of the pan is an R x R block mean (ideal-like box filter, no sensor-MTF matching).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

import numpy as np
from scipy import ndimage

from fusion.protocol import WaldPair, degrade

HIF = Path(__file__).resolve().parents[1] / "third_party" / "hif"


def _hif():
    if str(HIF) not in sys.path:
        sys.path.insert(0, str(HIF))
    import FUNCTION   # noqa: PLC0415  (vendored package, needs HIF on sys.path)

    _patch_vca_for_numpy2()
    return FUNCTION


def _patch_vca_for_numpy2() -> None:
    """NumPy >= 2.5 refuses float() on a (1, 1) array, used once in the library's VCA.

    The vendored file is left untouched: the one expression is rewritten in memory
    (``float(x)`` -> ``float(x.item())``, same value) and rebound in every module that imported
    ``vca`` (CNMF, HySure, MAP-SMM).
    """
    import inspect

    common = sys.modules["FUNCTION.common"]
    if getattr(common.vca, "_numpy2_patched", False):
        return
    old, new = "float(mean_r.T @ mean_r)", "float((mean_r.T @ mean_r).item())"
    source = inspect.getsource(common.vca)
    if old not in source:
        raise RuntimeError("unexpected FUNCTION.common.vca source; review the NumPy 2 patch")
    exec(compile(source.replace(old, new), common.__file__, "exec"), common.__dict__)  # noqa: S102
    common.vca._numpy2_patched = True
    for module in ("FUNCTION.cnmf", "FUNCTION.hysure", "FUNCTION.mapsmm"):
        sys.modules[module].vca = common.vca


# ------------------------------------------------------------------------------------------------
# Application modes (bilinear / hybrid)

def _lr_coordinates(rows_hr: int, cols_hr: int, ratio: int) -> np.ndarray:
    """Low-res (row, col) coordinates of every 10 m pixel centre, as in fuse_to_cog."""
    row, col = np.mgrid[0:rows_hr, 0:cols_hr].astype("float64")
    return np.stack([(row + 0.5) / ratio - 0.5, (col + 0.5) / ratio - 0.5])


def _sample(image: np.ndarray, coordinates: np.ndarray) -> np.ndarray:
    return ndimage.map_coordinates(image, coordinates, output=np.float32, order=1,
                                   mode="nearest", prefilter=False)


def bilinear(pair: WaldPair) -> np.ndarray:
    rows, cols = pair.msi_hr.shape[:2]
    coords = _lr_coordinates(rows, cols, pair.ratio)
    hsi = np.ascontiguousarray(pair.hsi_lr.transpose(2, 0, 1), dtype="float32")
    return np.stack([_sample(band, coords) for band in hsi], axis=-1).astype(np.float64)


def hybrid(pair: WaldPair, ms_lowpass_sigma: float | None = None) -> np.ndarray:
    """App hybrid. ms_lowpass_sigma=None: S2 block mean at 60 m, exactly as fuse_to_cog."""
    from geocore.m3_coregistration.sharpen import block_factors, fit_hybrid

    rows, cols = pair.msi_hr.shape[:2]
    hsi = np.ascontiguousarray(pair.hsi_lr.transpose(2, 0, 1), dtype="float32")   # (B, h, w)
    ms_hr = np.ascontiguousarray(pair.msi_hr.transpose(2, 0, 1), dtype="float32")  # (K, H, W)
    # fuse_to_cog: Sentinel-2 averaged onto the 60 m grid (Resampling.average = block mean).
    ms_lr = degrade(pair.msi_hr, pair.ratio, sigma=ms_lowpass_sigma)
    ms_lr = ms_lr.transpose(2, 0, 1).astype("float32")
    fit = fit_hybrid(hsi, ms_lr, pair.wavelengths_nm, list(pair.msi_names))
    coords = _lr_coordinates(rows, cols, pair.ratio)
    ms_up = np.stack([_sample(band, coords) for band in ms_lr])
    factors = block_factors(fit, ms_hr, ms_up, np)
    out = np.empty((len(hsi), rows, cols), dtype="float32")
    for position, band in enumerate(hsi):
        values = _sample(band, coords)
        factor = factors.factor(position)
        out[position] = values if factor is None else values * factor
    return out.transpose(1, 2, 0).astype(np.float64)


def hybrid_gauss(pair: WaldPair) -> np.ndarray:
    """LAB VARIANT, not in the app: hybrid with a Gaussian 60 m low-pass of Sentinel-2.

    sigma = R / 2.355 (FWHM = one 60 m pixel), the fixed filter of the library's MTF-GLP. It does
    not use the protocol's sigma, so it is not given the answer.
    """
    return hybrid(pair, ms_lowpass_sigma=pair.ratio / (2.0 * np.sqrt(2.0 * np.log(2.0))))


# ------------------------------------------------------------------------------------------------
# Generic GLP (box low-pass) — the library's MTF-GLP with its Gaussian low-pass replaced

def _glp_box_band(hs_band: np.ndarray, pan: np.ndarray, ratio: int, start_pos) -> np.ndarray:
    _hif()
    from FUNCTION.common import interp23tap_general

    hsu = interp23tap_general(hs_band, ratio, start_pos)[:, :, 0]
    low = degrade(pan[:, :, None], ratio, sigma=None)              # R x R block mean
    pan_lp = interp23tap_general(low, ratio, start_pos)[:, :, 0]
    cov = np.cov(hsu.ravel(), pan_lp.ravel())
    return hsu + cov[0, 1] / cov[1, 1] * (pan - pan_lp)


def glp_box(pair: WaldPair) -> np.ndarray:
    _hif()
    from FUNCTION.common import corrcoef_scalar, imresize_cube

    hs, ms, ratio = pair.hsi_lr, pair.msi_hr, pair.ratio
    low_ms = imresize_cube(ms, hs.shape[0], hs.shape[1], order=1)
    corr = np.array([[corrcoef_scalar(hs[:, :, j], low_ms[:, :, i]) for j in range(hs.shape[2])]
                     for i in range(ms.shape[2])])
    best = np.argmax(corr, axis=0)
    pos = (ratio // 2, ratio // 2)
    out = np.empty((*ms.shape[:2], hs.shape[2]))
    for j in range(hs.shape[2]):
        pan = ms[:, :, best[j]]
        # Even ratio: average of the two neighbouring phase choices, as in the library.
        out[:, :, j] = 0.5 * (_glp_box_band(hs[:, :, j], pan, ratio, pos)
                              + _glp_box_band(hs[:, :, j], pan, ratio, (pos[0] + 1, pos[1] + 1)))
    return out


# ------------------------------------------------------------------------------------------------
# Library methods

def _library(name: str) -> Callable[[WaldPair], np.ndarray]:
    def run(pair: WaldPair) -> np.ndarray:
        F = _hif()
        hs, ms = pair.hsi_lr, pair.msi_hr
        if name == "sfim":
            return F.sfim(hs, ms, 3)
        if name == "mtf_glp":
            return F.mtf_glp(hs, ms, 1)
        if name == "hysure":
            return F.hysure(hs, ms, iterations=200)
        if name == "fuse":
            return F.fuse(hs, ms, iterations=0)
        return getattr(F, name)(hs, ms)
    run.__name__ = name
    return run


METHODS: dict[str, Callable[[WaldPair], np.ndarray]] = {
    "bilinear": bilinear,
    "hybrid": hybrid,
    "hybrid_gauss": hybrid_gauss,
    "sfim": _library("sfim"),
    "gsa": _library("gsa"),
    "glp": glp_box,
    "mtf_glp": _library("mtf_glp"),
    "cnmf": _library("cnmf"),
    "hysure": _library("hysure"),
    "mapsmm": _library("mapsmm"),
    "fuse": _library("fuse"),
}

LABELS = {
    "bilinear": "Bilinéaire", "hybrid": "Hybride (app)",
    "hybrid_gauss": "Hybride-gauss (labo)", "reference": "Vérité terrain", "sfim": "SFIM", "gsa": "GSA",
    "glp": "GLP", "mtf_glp": "MTF-GLP", "cnmf": "CNMF", "hysure": "HySure",
    "mapsmm": "MAP-SMM", "fuse": "FUSE",
}
