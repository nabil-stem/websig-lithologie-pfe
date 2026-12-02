"""Wald protocol: simulate an (EMIT-like HSI 60 m, Sentinel-2-like MSI 10 m) pair from one cube.

The reference hyperspectral cube plays the role of the *unknown* 10 m hyperspectral truth:

1. **Crop** to a multiple of the ratio R = 6 (EMIT 60 m / Sentinel-2 10 m).
2. **Low-resolution HSI** = Gaussian blur (MTF-like) then decimation by R. The blur and the
   decimation are one separable linear operator: low-resolution pixel q is the Gaussian-weighted
   mean of high-resolution pixels around the centre of its R x R footprint, position q*R + (R-1)/2
   (pixel-centre convention of the application: 60 m pixel q covers 10 m pixels [qR, qR + R)).
   Default sigma: the Gaussian whose MTF equals 0.25 at the low-resolution Nyquist frequency
   1/(2R) cycles/pixel, the usual choice in pansharpening studies (Vivone et al., 2015):
   sigma = R * sqrt(-2 ln 0.25) / pi = 3.18 high-resolution pixels for R = 6. The kernel is
   truncated at 3 sigma and renormalised at image borders. A "box" option (plain R x R block mean,
   as in our earlier real-EMIT benchmark) is available for sensitivity tests.
3. **High-resolution MSI** = reference spectra integrated with Gaussian spectral response
   functions (centre and FWHM of ``S2_BANDS``). A Sentinel-2 band is simulated only if its whole
   FWHM interval lies inside the sensor's wavelength range: AVIRIS (400-2500 nm) gets all 10 bands
   (B02-B8A, B11, B12); ROSIS / Pavia (430-860 nm) gets only B02, B03, B04, B05, B06, B07
   (B08 and B8A extend beyond 860 nm, B11/B12 are in the SWIR).
4. Optional white Gaussian **noise** at a given SNR (dB, per band, relative to the band mean),
   added to both simulated images.

All cubes are band-last (rows, cols, bands), as returned by ``common.datasets``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from geocore.m3_coregistration import S2_BANDS

RATIO = 6
NYQUIST_GAIN = 0.25


def mtf_sigma(ratio: int = RATIO, nyquist_gain: float = NYQUIST_GAIN) -> float:
    """Std (high-resolution pixels) of the Gaussian whose MTF is `nyquist_gain` at 1/(2*ratio)."""
    return ratio * np.sqrt(-2.0 * np.log(nyquist_gain)) / np.pi


@dataclass
class WaldPair:
    """Simulated inputs and the reference they must reproduce."""

    name: str
    reference: np.ndarray       # (H, W, B) high-resolution HSI truth
    hsi_lr: np.ndarray          # (H/R, W/R, B) simulated EMIT-like image
    msi_hr: np.ndarray          # (H, W, K) simulated Sentinel-2-like image
    wavelengths_nm: np.ndarray  # (B,)
    msi_names: list[str]
    msi_centres_nm: np.ndarray  # (K,)
    ratio: int
    sigma: float | None         # None = box degradation
    snr_db: float | None
    srf: np.ndarray             # (K, B) normalised spectral response matrix

    def describe(self) -> dict:
        return {
            "dataset": self.name, "reference_shape": list(self.reference.shape),
            "hsi_lr_shape": list(self.hsi_lr.shape), "msi_shape": list(self.msi_hr.shape),
            "msi_bands": self.msi_names, "ratio": self.ratio,
            "blur": "box" if self.sigma is None else f"gaussian sigma={self.sigma:.3f}",
            "snr_db": self.snr_db,
        }


def crop_to_ratio(cube: np.ndarray, ratio: int = RATIO) -> np.ndarray:
    """Keep the top-left block whose size is a multiple of `ratio` on both axes."""
    rows, cols = (cube.shape[0] // ratio) * ratio, (cube.shape[1] // ratio) * ratio
    if rows == 0 or cols == 0:
        raise ValueError("image smaller than the resolution ratio")
    return cube[:rows, :cols]


def gaussian_decimation_matrix(n_hr: int, ratio: int, sigma: float) -> np.ndarray:
    """(n_hr / ratio, n_hr) matrix: Gaussian weights around each low-res footprint centre."""
    n_lr = n_hr // ratio
    centres = np.arange(n_lr) * ratio + (ratio - 1) / 2.0
    offsets = np.arange(n_hr)[None, :] - centres[:, None]
    weights = np.exp(-0.5 * (offsets / sigma) ** 2)
    weights[np.abs(offsets) > 3.0 * sigma] = 0.0
    return weights / weights.sum(axis=1, keepdims=True)


def box_decimation_matrix(n_hr: int, ratio: int) -> np.ndarray:
    """(n_hr / ratio, n_hr) block-mean matrix."""
    n_lr = n_hr // ratio
    matrix = np.zeros((n_lr, n_hr))
    for q in range(n_lr):
        matrix[q, q * ratio:(q + 1) * ratio] = 1.0 / ratio
    return matrix


def degrade(cube: np.ndarray, ratio: int = RATIO, sigma: float | None = None) -> np.ndarray:
    """Spatial degradation of a (H, W, C) cube: Gaussian blur + decimation (box if sigma None)."""
    rows, cols = cube.shape[:2]
    if rows % ratio or cols % ratio:
        raise ValueError("crop the cube to a multiple of the ratio first")
    if sigma is None:
        d_rows, d_cols = box_decimation_matrix(rows, ratio), box_decimation_matrix(cols, ratio)
    else:
        d_rows = gaussian_decimation_matrix(rows, ratio, sigma)
        d_cols = gaussian_decimation_matrix(cols, ratio, sigma)
    return np.einsum("qi,ijc,pj->qpc", d_rows, cube, d_cols, optimize=True)


def s2_bands_in_range(wavelengths_nm: np.ndarray, min_bands: int = 1) -> list[str]:
    """Sentinel-2 bands whose whole FWHM lies in the sensor range and holds >= min_bands bands."""
    wl = np.asarray(wavelengths_nm, dtype=float)
    keep = []
    for name, (centre, fwhm, _res) in S2_BANDS.items():
        lo, hi = centre - fwhm / 2, centre + fwhm / 2
        inside = (wl >= lo) & (wl <= hi)
        if lo >= wl.min() and hi <= wl.max() and inside.sum() >= min_bands:
            keep.append(name)
    return keep


def spectral_response(wavelengths_nm: np.ndarray, names: list[str]) -> np.ndarray:
    """(K, B) Gaussian SRFs sampled at the HSI band centres, weighted by local band spacing.

    The spacing weight makes the sum a quadrature of the SRF integral, so a removed water band
    (gap in the wavelength list) is not compensated by over-weighting its neighbours.
    """
    wl = np.asarray(wavelengths_nm, dtype=float)
    spacing = np.gradient(wl)
    srf = np.zeros((len(names), wl.size))
    for k, name in enumerate(names):
        centre, fwhm, _res = S2_BANDS[name]
        sigma = fwhm / (2.0 * np.sqrt(2.0 * np.log(2.0)))
        weights = np.exp(-0.5 * ((wl - centre) / sigma) ** 2) * spacing
        weights[np.abs(wl - centre) > 3.0 * sigma] = 0.0
        srf[k] = weights / weights.sum()
    return srf


def add_noise(cube: np.ndarray, snr_db: float, rng: np.random.Generator) -> np.ndarray:
    """White Gaussian noise, per band std = |band mean| / 10^(snr/20)."""
    std = np.abs(cube.mean(axis=(0, 1))) / 10.0 ** (snr_db / 20.0)
    return cube + rng.standard_normal(cube.shape) * std


def simulate(
    name: str, cube: np.ndarray, wavelengths_nm: np.ndarray, ratio: int = RATIO,
    blur: str = "gaussian", nyquist_gain: float = NYQUIST_GAIN, snr_db: float | None = None,
    seed: int = 0,
) -> WaldPair:
    """Build the Wald pair. `blur` is "gaussian" (MTF-matched, default) or "box"."""
    if blur not in ("gaussian", "box"):
        raise ValueError("blur must be 'gaussian' or 'box'")
    reference = np.ascontiguousarray(crop_to_ratio(np.asarray(cube, dtype=np.float64), ratio))
    wl = np.asarray(wavelengths_nm, dtype=float)
    sigma = mtf_sigma(ratio, nyquist_gain) if blur == "gaussian" else None
    names = s2_bands_in_range(wl)
    srf = spectral_response(wl, names)
    hsi_lr = degrade(reference, ratio, sigma)
    msi_hr = reference @ srf.T
    if snr_db is not None:
        rng = np.random.default_rng(seed)
        hsi_lr, msi_hr = add_noise(hsi_lr, snr_db, rng), add_noise(msi_hr, snr_db, rng)
    centres = np.array([S2_BANDS[n][0] for n in names])
    return WaldPair(name, reference, hsi_lr, msi_hr, wl, names, centres, ratio, sigma, snr_db, srf)
