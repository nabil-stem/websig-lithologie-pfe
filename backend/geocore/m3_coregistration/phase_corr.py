"""Hann + Gaussian weighted phase correlation, ported from recalage.py."""

import numpy as np
from skimage.filters import window
from skimage.registration import phase_cross_correlation


def prepare(image: np.ndarray) -> np.ndarray:
    """Fill nonfinite pixels with the finite mean, demean and apply a 2-D Hann window."""
    image = np.asarray(image, dtype=float)
    if image.ndim != 2 or min(image.shape) < 2:
        raise ValueError("image must be 2-D with both dimensions at least 2")
    finite = np.isfinite(image)
    if not finite.any():
        raise ValueError("image must contain finite pixels")
    filled = np.where(finite, image, image[finite].mean())
    return (filled - filled.mean()) * window("hann", image.shape)


def whiten(image: np.ndarray, fc: float = 0.15) -> np.ndarray:
    """Unit Fourier amplitude multiplied by a Gaussian low-pass in cycles/pixel."""
    if not np.isfinite(fc) or fc <= 0:
        raise ValueError("fc must be finite and positive")
    image = np.asarray(image, dtype=float)
    if image.ndim != 2:
        raise ValueError("image must be 2-D")
    spectrum = np.fft.fft2(image)
    fy = np.fft.fftfreq(image.shape[0])[:, None]
    fx = np.fft.fftfreq(image.shape[1])[None, :]
    weight = np.exp(-(fx**2 + fy**2) / (2 * fc**2))
    return np.fft.ifft2(spectrum / (np.abs(spectrum) + 1e-12) * weight).real


def phase_correlation(
    reference: np.ndarray, moving: np.ndarray,
    fc: float | None = 0.15, upsample: int = 100,
) -> tuple[float, float, float]:
    """Return (dy, dx, error): moving(p+d)==reference(p); dy>0 south, dx>0 east.

    Quality is skimage's normalized RMS error (smaller is better). With fc=None,
    use ordinary phase normalization without Gaussian weighting.
    """
    reference, moving = np.asarray(reference), np.asarray(moving)
    if reference.shape != moving.shape:
        raise ValueError("reference and moving must have the same shape")
    if not isinstance(upsample, (int, np.integer)) or upsample < 1:
        raise ValueError("upsample must be a positive integer")
    ref, mov = prepare(reference), prepare(moving)
    if not np.any(ref) or not np.any(mov):
        raise ValueError("phase correlation requires texture in both images")
    if fc is not None:
        ref, mov = whiten(ref, fc), whiten(mov, fc)
    shift, quality, _ = phase_cross_correlation(
        ref, mov, upsample_factor=upsample,
        normalization=None if fc is not None else "phase",
    )
    return float(-shift[0]), float(-shift[1]), float(quality)
