"""Hybrid HSI–MSI detail injection for the M3 fusion (SFIM family, Liu 2000).

Bilinear upsampling of EMIT (60 m) to the Sentinel-2 grid (10 m) creates no spatial detail. The
hybrid sharpening multiplies each upsampled HSI band by a *spatial modulation factor* measured on
Sentinel-2: the ratio between the 10 m reflectance and its own 60 m low-pass, both seen through the
same interpolation as the HSI.

- **VNIR (< 1300 nm)**, where Sentinel-2 has 8 bands: one non-negative regression "pan" per HSI band
  (NNLS on [S2, 1], fitted at 60 m), factor = pan(10 m) / pan(60 m). Benchmark (Wald protocol,
  Khouribga): the Fe³⁺ 900 nm band depth improves (r 0.84 → 0.91).
- **SWIR (≥ 1300 nm)**, where Sentinel-2 has only two very wide bands (B11 94 nm, B12 185 nm): one
  factor per spectral region (B11 for 1300–1900 nm, B12 above). Every band of a region gets the
  *same* factor at a given pixel, so band ratios — and therefore continuum-removed band depths
  (Al-OH 2205, CO₃ 2330, …) — are exactly those of the 60 m data. No mineral detail is invented.

Wald-protocol benchmark on the real Khouribga tile (EMIT 360 → 60 m, ratio 6): PSNR 28.4 → 31.1 dB,
SAM 0.89° → 0.60°, ERGAS 1.02 → 0.76 versus bilinear. Methods that inject per-band detail in the
SWIR (GLP, GSA, CNMF, HySure, FUSE, MAPSMM) all degrade the CO₃ / Al-OH band depths (r 0.17–0.86).

All array code runs on NumPy/SciPy or, unchanged, on CuPy (``cupyx.scipy.ndimage``).
"""

from __future__ import annotations

import os
import warnings
from dataclasses import dataclass, field
from types import ModuleType

import numpy as np

VNIR_MAX_NM = 1300.0
# SWIR region → Sentinel-2 band providing its single modulation factor.
SWIR_REGIONS: tuple[tuple[float, float, str], ...] = (
    (1300.0, 1900.0, "B11"), (1900.0, 2600.0, "B12"),
)
# Bounds on the modulation factor: protects against near-zero low-pass values (water, deep shadow)
# while leaving real 10 m contrast untouched (a 10 m pixel 4× brighter than its 60 m neighbourhood).
FACTOR_LIMITS = (0.25, 4.0)


@dataclass
class HybridFit:
    """Low-resolution fit (always on CPU): NNLS pans for VNIR bands, region map for SWIR bands."""

    vnir: np.ndarray            # positions (in the HSI band list) sharpened with an NNLS pan
    coef: np.ndarray            # (K + 1, len(vnir)) non-negative coefficients on [S2 bands, 1]
    swir: np.ndarray            # positions sharpened with one region factor
    swir_ms: np.ndarray         # S2 band position used by each SWIR band
    unsharpened: np.ndarray     # positions left bilinear (no usable S2 band)
    fit_pixels: int
    vnir_rmse: float | None     # low-resolution fit residual of the VNIR pans (reflectance)
    ms_names: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "method": "hybrid",
            "vnir_bands": int(len(self.vnir)), "swir_bands": int(len(self.swir)),
            "unsharpened_bands": int(len(self.unsharpened)), "fit_pixels": int(self.fit_pixels),
            "vnir_fit_rmse": None if self.vnir_rmse is None else round(self.vnir_rmse, 5),
            "swir_regions": {ms: [lo, hi] for lo, hi, ms in SWIR_REGIONS if ms in self.ms_names},
            "factor_limits": list(FACTOR_LIMITS),
        }


def _nnls_columns(A: np.ndarray, Y: np.ndarray) -> np.ndarray:
    """NNLS for every column of Y, reduced exactly to a (K+1)² problem through Cholesky.

    ||Ax − y||² = ||Lᵀx − L⁻¹Aᵀy||² + const with AᵀA = LLᵀ: identical solution, ~30× faster.
    """
    from scipy.linalg import cholesky, solve_triangular
    from scipy.optimize import nnls

    gram = A.T @ A
    gram += np.eye(len(gram)) * 1e-12 * max(np.trace(gram), 1.0)   # rank safety, negligible
    L = cholesky(gram, lower=True)
    rhs = solve_triangular(L, A.T @ Y, lower=True)
    return np.stack([nnls(L.T, rhs[:, j])[0] for j in range(Y.shape[1])], axis=1)


def fit_hybrid(
    hsi_lr: np.ndarray, ms_lr: np.ndarray, wavelengths_nm: np.ndarray, ms_names: list[str],
) -> HybridFit:
    """Fit on co-located low-resolution pixels: hsi_lr (B, h, w), ms_lr (K, h, w), NaN = nodata."""
    hsi_lr, ms_lr = np.asarray(hsi_lr), np.asarray(ms_lr)
    wl = np.asarray(wavelengths_nm, dtype=float)
    if hsi_lr.ndim != 3 or ms_lr.ndim != 3 or hsi_lr.shape[1:] != ms_lr.shape[1:]:
        raise ValueError("hsi_lr and ms_lr must be (bands, rows, cols) on the same grid")
    if wl.shape != (hsi_lr.shape[0],) or len(ms_names) != ms_lr.shape[0]:
        raise ValueError("one wavelength per HSI band and one name per MSI band are required")
    vnir = np.flatnonzero(wl < VNIR_MAX_NM)
    swir, swir_ms, unsharpened = [], [], []
    for position in np.flatnonzero(wl >= VNIR_MAX_NM):
        band = next((ms for lo, hi, ms in SWIR_REGIONS if lo <= wl[position] < hi), None)
        if band in ms_names:
            swir.append(position)
            swir_ms.append(ms_names.index(band))
        else:
            unsharpened.append(position)

    K = ms_lr.shape[0]
    hs_flat = hsi_lr[vnir].reshape(len(vnir), -1).T.astype("float64")
    ms_flat = ms_lr.reshape(K, -1).T.astype("float64")
    valid = np.isfinite(ms_flat).all(1) & np.isfinite(hs_flat).all(1) & (ms_flat > 0).all(1)
    fit_pixels = int(valid.sum())
    coef = np.zeros((K + 1, len(vnir)))
    rmse = None
    if len(vnir) and fit_pixels >= 4 * (K + 1):
        A = np.column_stack([ms_flat[valid], np.ones(fit_pixels)])
        coef = _nnls_columns(A, hs_flat[valid])
        rmse = float(np.sqrt(np.mean((A @ coef - hs_flat[valid]) ** 2)))
    elif len(vnir):
        # Too few clear pixels to fit a pan: leave the VNIR bands bilinear rather than guess.
        unsharpened = sorted([*unsharpened, *vnir.tolist()])
        vnir = np.array([], dtype=int)
        coef = np.zeros((K + 1, 0))
    return HybridFit(
        vnir=np.asarray(vnir, dtype=int), coef=coef, swir=np.asarray(swir, dtype=int),
        swir_ms=np.asarray(swir_ms, dtype=int), unsharpened=np.asarray(unsharpened, dtype=int),
        fit_pixels=fit_pixels, vnir_rmse=rmse, ms_names=list(ms_names),
    )


@dataclass
class BlockFactors:
    """Per-block modulation factors; immutable once built, so bands can be processed in threads."""

    xp: ModuleType
    ms_hr: object        # (K, rows, cols)
    ms_up: object        # (K, rows, cols)
    region: object       # (K, rows, cols) clipped ratio ms_hr / ms_up, 1 where undefined
    coef: object         # (K + 1, n_vnir)
    vnir_column: dict[int, int]
    swir_band: dict[int, int]

    def factor(self, position: int):
        """Factor for one HSI band position, or None if the band stays bilinear."""
        xp = self.xp
        if position in self.vnir_column:
            j = self.vnir_column[position]
            w, c = self.coef[:-1, j], self.coef[-1, j]
            p_hr = xp.tensordot(w, self.ms_hr, axes=1) + c
            p_lr = xp.tensordot(w, self.ms_up, axes=1) + c
            return _safe_ratio(xp, p_hr, p_lr)
        if position in self.swir_band:
            return self.region[self.swir_band[position]]
        return None


def _safe_ratio(xp, numerator, denominator):
    lo, hi = FACTOR_LIMITS
    ok = xp.isfinite(numerator) & xp.isfinite(denominator) & (denominator > 1e-6)
    ratio = xp.clip(numerator / xp.where(ok, denominator, 1.0), lo, hi)
    return xp.where(ok, ratio, 1.0).astype(numerator.dtype)


def block_factors(fit: HybridFit, ms_hr, ms_up, xp: ModuleType = np) -> BlockFactors:
    """ms_hr: Sentinel-2 at 10 m for the block; ms_up: its 60 m low-pass sampled like the HSI."""
    ms_hr = xp.asarray(ms_hr, dtype=xp.float32)
    ms_up = xp.asarray(ms_up, dtype=xp.float32)
    return BlockFactors(
        xp=xp, ms_hr=ms_hr, ms_up=ms_up, region=_safe_ratio(xp, ms_hr, ms_up),
        coef=xp.asarray(fit.coef, dtype=xp.float32),
        vnir_column={int(p): j for j, p in enumerate(fit.vnir)},
        swir_band={int(p): int(k) for p, k in zip(fit.swir, fit.swir_ms, strict=True)},
    )


# ------------------------------------------------------------------------------------------------
# Spectral binning (×2 by default): halves the fused cube and the fusion time, SNR × √2. With EMIT's
# ≈ 7.5 nm sampling, ×2 gives ≈ 15 nm — the kaolinite 2165/2205 nm doublet stays resolved and the
# ± 20 nm band-depth search keeps 2–3 bands. Bands are never averaged across an atmospheric gap.

@dataclass
class SpectralBins:
    wavelengths_nm: np.ndarray
    fwhm_nm: np.ndarray | None
    names: list[str]
    groups: list[list[int]]     # original band indexes (0-based) of each output band


@dataclass
class BinnedBands(SpectralBins):
    data: np.ndarray            # (G, rows, cols) float32


def spectral_bins(
    wavelengths_nm: np.ndarray, good: np.ndarray,
    fwhm_nm: np.ndarray | None = None, factor: int = 2,
    *, max_gap_nm: float | None = None,
) -> SpectralBins:
    """Plan bins of consecutive good bands without accessing the reflectance data."""
    if factor < 1:
        raise ValueError("factor must be a positive integer")
    wl = np.asarray(wavelengths_nm, dtype=float)
    groups: list[list[int]] = []
    current: list[int] = []
    for i in np.flatnonzero(good):
        if current and (
            i != current[-1] + 1 or len(current) == factor
            or (max_gap_nm is not None and abs(wl[i] - wl[current[-1]]) > max_gap_nm)
        ):
            groups.append(current)
            current = []
        current.append(int(i))
    if current:
        groups.append(current)
    if not groups:
        raise ValueError("no good HSI band to bin")
    fw = None
    if fwhm_nm is not None:
        f = np.asarray(fwhm_nm, dtype=float)
        # Effective width of an average of adjacent bands ≈ span of centres + mean FWHM.
        fw = np.array([np.ptp(wl[m]) + np.nanmean(f[m]) for m in groups])
    names = [f"HSI_b{m[0] + 1:03d}" if len(m) == 1 else f"HSI_b{m[0] + 1:03d}-{m[-1] + 1:03d}"
             for m in groups]
    return SpectralBins(np.array([wl[m].mean() for m in groups]), fw, names, groups)


def bin_spectral(
    cube: np.ndarray, wavelengths_nm: np.ndarray, good: np.ndarray,
    fwhm_nm: np.ndarray | None = None, factor: int = 2,
) -> BinnedBands:
    """Average `factor` consecutive *good* bands; groups never span a bad band (gap)."""
    cube = np.asarray(cube)
    wl = np.asarray(wavelengths_nm, dtype=float)
    good = np.asarray(good, dtype=bool)
    if cube.ndim != 3 or wl.shape != (cube.shape[0],) or good.shape != wl.shape:
        raise ValueError("cube must be (bands, rows, cols) with one wavelength and flag per band")
    bins = spectral_bins(wl, good, fwhm_nm, factor)
    data = np.empty((len(bins.groups), *cube.shape[1:]), dtype="float32")
    for g, members in enumerate(bins.groups):
        with warnings.catch_warnings():   # all-NaN pixels stay NaN (nodata)
            warnings.simplefilter("ignore", RuntimeWarning)
            data[g] = np.nanmean(cube[members].astype("float32"), axis=0)
    return BinnedBands(bins.wavelengths_nm, bins.fwhm_nm, bins.names, bins.groups, data)


# ------------------------------------------------------------------------------------------------
# Array backend: NumPy/SciPy by default, CuPy when requested and available.

@dataclass(frozen=True)
class Backend:
    name: str                   # "cpu" | "gpu"
    xp: ModuleType
    ndimage: ModuleType
    device: str

    def to_host(self, array) -> np.ndarray:
        return array.get() if self.name == "gpu" else np.asarray(array)


def select_backend(preference: str | None = None) -> Backend:
    """Pick the array backend from `preference` or WEBSIG_USE_GPU.

    "auto" (default): GPU if CuPy and a CUDA device are usable; "1"/"gpu": required; "0"/"cpu".
    """
    import scipy.ndimage as ndimage

    pref = (preference or os.environ.get("WEBSIG_USE_GPU", "auto")).strip().lower()
    cpu = Backend("cpu", np, ndimage, "CPU")
    if pref in ("0", "false", "cpu", "no"):
        return cpu
    try:
        import cupy
        import cupyx.scipy.ndimage as cundimage

        if cupy.cuda.runtime.getDeviceCount() < 1:
            raise RuntimeError("no CUDA device")
        name = cupy.cuda.runtime.getDeviceProperties(0)["name"]
        name = name.decode() if isinstance(name, bytes) else str(name)
        return Backend("gpu", cupy, cundimage, name)
    except Exception as error:   # ImportError, CUDA driver errors, …
        if pref in ("1", "true", "gpu", "yes"):
            raise RuntimeError(
                f"GPU requested (WEBSIG_USE_GPU={pref}) but unavailable: {error}") from error
        return cpu
