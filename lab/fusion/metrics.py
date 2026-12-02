"""Quality metrics for HSI–MSI fusion (cubes are band-last: rows, cols, bands).

Full-reference (Wald protocol, the reference is the true high-resolution cube):
    SAM (deg, mean over pixels), ERGAS, RMSE, PSNR (mean over bands), SSIM (mean over bands),
    Q / UIQI (Wang & Bovik, 32 x 32 sliding window, mean over bands), CC (mean over bands),
    sCC (correlation of 3 x 3 Laplacian high-pass images = spatial detail), band-depth Pearson r.
No-reference (real data): QNR = (1 - D_lambda) (1 - D_s) (Alparone et al., 2008), with the
    multispectral image playing the role of the panchromatic one (D_s averaged over its bands).

Q2n (the hypercomplex extension of Q4) is NOT implemented: with ~200 bands it needs a 256-dim
Cayley-Dickson algebra and we had no trustworthy reference implementation to validate it against.
The band-wise mean Q is reported instead (it ignores inter-band, i.e. spectral, distortion — SAM
covers that).
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage

from geocore.m4_segmentation.spectral_features import FEATURES, band_depth

EPS = 1e-12
Q_WINDOW = 32
LAPLACIAN = np.array([[-1.0, -1.0, -1.0], [-1.0, 8.0, -1.0], [-1.0, -1.0, -1.0]])


def _check(reference: np.ndarray, fused: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    reference, fused = np.asarray(reference, float), np.asarray(fused, float)
    if reference.shape != fused.shape or reference.ndim != 3:
        raise ValueError(f"shape mismatch: {reference.shape} vs {fused.shape}")
    return reference, fused


# ------------------------------------------------------------------------------------------------
# Spectral and radiometric fidelity

def sam(reference: np.ndarray, fused: np.ndarray) -> float:
    """Mean spectral angle in degrees (0 = same spectral shape, insensitive to a gain)."""
    reference, fused = _check(reference, fused)
    dot = np.sum(reference * fused, axis=-1)
    norms = np.linalg.norm(reference, axis=-1) * np.linalg.norm(fused, axis=-1)
    cos = np.clip(dot / np.maximum(norms, EPS), -1.0, 1.0)
    return float(np.degrees(np.arccos(cos)).mean())


def band_rmse(reference: np.ndarray, fused: np.ndarray) -> np.ndarray:
    reference, fused = _check(reference, fused)
    return np.sqrt(np.mean((reference - fused) ** 2, axis=(0, 1)))


def rmse(reference: np.ndarray, fused: np.ndarray) -> float:
    reference, fused = _check(reference, fused)
    return float(np.sqrt(np.mean((reference - fused) ** 2)))


def ergas(reference: np.ndarray, fused: np.ndarray, ratio: int) -> float:
    """100/R * sqrt(mean_b (RMSE_b / mean_b)^2); R = low/high resolution ratio (6)."""
    means = np.abs(np.asarray(reference, float).mean(axis=(0, 1)))
    relative = band_rmse(reference, fused) / np.maximum(means, EPS)
    return float(100.0 / ratio * np.sqrt(np.mean(relative ** 2)))


def psnr(reference: np.ndarray, fused: np.ndarray) -> float:
    """Mean over bands of 10 log10(max_b^2 / MSE_b), max_b = reference band maximum (dB)."""
    reference, fused = _check(reference, fused)
    mse = np.mean((reference - fused) ** 2, axis=(0, 1))
    peak = np.max(reference, axis=(0, 1)) ** 2
    with np.errstate(divide="ignore"):
        values = 10.0 * np.log10(peak / mse)
    return float(np.mean(values))     # +inf when every band is identical


def _pearson(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a.ravel() - a.mean(), b.ravel() - b.mean()
    den = np.sqrt(np.sum(a * a) * np.sum(b * b))
    if den < EPS:
        return 1.0 if np.allclose(a, b) else 0.0
    return float(np.sum(a * b) / den)


def cc(reference: np.ndarray, fused: np.ndarray) -> float:
    """Mean over bands of the Pearson correlation coefficient."""
    reference, fused = _check(reference, fused)
    return float(np.mean([_pearson(reference[..., b], fused[..., b])
                          for b in range(reference.shape[-1])]))


def scc(reference: np.ndarray, fused: np.ndarray) -> float:
    """Spatial CC: correlation of Laplacian high-pass images (1-pixel border excluded)."""
    reference, fused = _check(reference, fused)
    values = []
    for b in range(reference.shape[-1]):
        hr = ndimage.convolve(reference[..., b], LAPLACIAN, mode="nearest")[1:-1, 1:-1]
        hf = ndimage.convolve(fused[..., b], LAPLACIAN, mode="nearest")[1:-1, 1:-1]
        values.append(_pearson(hr, hf))
    return float(np.mean(values))


def ssim(reference: np.ndarray, fused: np.ndarray) -> float:
    """Mean over bands of skimage SSIM (7 x 7 window, data range of the reference band)."""
    from skimage.metrics import structural_similarity

    reference, fused = _check(reference, fused)
    values = []
    for b in range(reference.shape[-1]):
        ref_b = reference[..., b]
        data_range = max(float(ref_b.max() - ref_b.min()), EPS)
        values.append(structural_similarity(ref_b, fused[..., b], data_range=data_range))
    return float(np.mean(values))


# ------------------------------------------------------------------------------------------------
# Universal image quality index (Wang & Bovik 2002)

def q_map(x: np.ndarray, y: np.ndarray, window: int = Q_WINDOW) -> np.ndarray:
    """Q on every full `window` x `window` sliding window of two 2-D images."""
    window = min(window, x.shape[0], x.shape[1])
    def local_mean(image):
        filtered = ndimage.uniform_filter(image, size=window, mode="reflect")
        half_lo, half_hi = window // 2, window - window // 2 - 1   # keep fully-inside windows
        return filtered[half_lo:x.shape[0] - half_hi, half_lo:x.shape[1] - half_hi]
    mx, my = local_mean(x), local_mean(y)
    vx = np.maximum(local_mean(x * x) - mx * mx, 0.0)
    vy = np.maximum(local_mean(y * y) - my * my, 0.0)
    cxy = local_mean(x * y) - mx * my
    num = 4.0 * cxy * mx * my
    den = (vx + vy) * (mx * mx + my * my)
    flat = den < EPS
    q = np.where(flat, 0.0, num / np.where(flat, 1.0, den))
    # Two flat windows: Q = 1 if they are equal, 0 otherwise (Q is undefined there).
    same = flat & np.isclose(mx, my) & (vx < EPS) & (vy < EPS)
    return np.where(same, 1.0, q)


def q_index(reference: np.ndarray, fused: np.ndarray, window: int = Q_WINDOW) -> float:
    """Mean over bands of the mean sliding-window Q (UIQI)."""
    reference, fused = _check(reference, fused)
    return float(np.mean([q_map(reference[..., b], fused[..., b], window).mean()
                          for b in range(reference.shape[-1])]))


# ------------------------------------------------------------------------------------------------
# Absorption band depth (the geologist's features)

def usable_features(wavelengths_nm: np.ndarray, search_half_width_nm: float = 20.0) -> list[str]:
    """Features whose two shoulders lie inside the data range and whose centre window has bands."""
    wl = np.asarray(wavelengths_nm, dtype=float)
    keys = []
    for key, f in FEATURES.items():
        inside = wl.min() <= f.left_shoulder_nm and f.right_shoulder_nm <= wl.max()
        if inside and (np.abs(wl - f.center_nm) <= search_half_width_nm).any():
            keys.append(key)
    return keys


def band_depth_agreement(
    reference: np.ndarray, fused: np.ndarray, wavelengths_nm: np.ndarray,
) -> dict[str, dict[str, float]]:
    """Per feature: Pearson r and RMSE between reference and fused band-depth maps."""
    reference, fused = _check(reference, fused)
    out = {}
    for key in usable_features(wavelengths_nm):
        a = band_depth(wavelengths_nm, reference, FEATURES[key]).ravel()
        b = band_depth(wavelengths_nm, fused, FEATURES[key]).ravel()
        ok = np.isfinite(a) & np.isfinite(b)
        out[key] = {"r": _pearson(a[ok], b[ok]) if ok.sum() > 2 else float("nan"),
                    "rmse": float(np.sqrt(np.mean((a[ok] - b[ok]) ** 2))) if ok.any()
                    else float("nan")}
    return out


# ------------------------------------------------------------------------------------------------
# No-reference QNR (Alparone et al. 2008), Q evaluated on non-overlapping blocks

def _block_stack(cube: np.ndarray, block: int) -> np.ndarray:
    """(rows, cols, C) -> (n_blocks, block*block, C), dropping incomplete border blocks."""
    rows, cols = (cube.shape[0] // block) * block, (cube.shape[1] // block) * block
    c = cube[:rows, :cols].reshape(rows // block, block, cols // block, block, cube.shape[2])
    return c.transpose(0, 2, 1, 3, 4).reshape(-1, block * block, cube.shape[2])


def _block_q(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Q between every channel of x (n, N, L) and every channel of y (n, N, K) -> (L, K)."""
    mx, my = x.mean(axis=1), y.mean(axis=1)                         # (n, L), (n, K)
    xc, yc = x - mx[:, None, :], y - my[:, None, :]
    cov = np.matmul(xc.transpose(0, 2, 1), yc) / x.shape[1]          # batched BLAS (n, L, K)
    vx, vy = (xc ** 2).mean(axis=1), (yc ** 2).mean(axis=1)
    num = 4.0 * cov * mx[:, :, None] * my[:, None, :]
    den = (vx[:, :, None] + vy[:, None, :]) * (mx[:, :, None] ** 2 + my[:, None, :] ** 2)
    return np.where(den < EPS, 0.0, num / np.where(den < EPS, 1.0, den)).mean(axis=0)


def qnr(
    fused: np.ndarray, hsi_lr: np.ndarray, msi_hr: np.ndarray, msi_lr: np.ndarray, ratio: int,
    lr_block: int = 8, p: float = 1.0, q: float = 1.0,
) -> dict[str, float]:
    """D_lambda, D_s and QNR. msi_lr = the MSI degraded to the HSI resolution.

    D_lambda: change of the inter-band Q of the HSI between low (input) and high (fused) resolution.
    D_s: change of Q between each HSI band and each MSI band, from low to high resolution.
    """
    hr_block = lr_block * ratio
    f_blocks, h_blocks = _block_stack(fused, hr_block), _block_stack(hsi_lr, lr_block)
    m_blocks, ml_blocks = _block_stack(msi_hr, hr_block), _block_stack(msi_lr, lr_block)
    q_ff, q_hh = _block_q(f_blocks, f_blocks), _block_q(h_blocks, h_blocks)
    n = q_ff.shape[0]
    off = ~np.eye(n, dtype=bool)
    d_lambda = float(np.mean(np.abs(q_ff - q_hh)[off] ** p) ** (1.0 / p)) if n > 1 else 0.0
    q_fm, q_hm = _block_q(f_blocks, m_blocks), _block_q(h_blocks, ml_blocks)
    d_s = float(np.mean(np.abs(q_fm - q_hm) ** q) ** (1.0 / q))
    return {"D_lambda": d_lambda, "D_s": d_s, "QNR": (1.0 - d_lambda) * (1.0 - d_s)}


# ------------------------------------------------------------------------------------------------

def full_reference(
    reference: np.ndarray, fused: np.ndarray, ratio: int, wavelengths_nm: np.ndarray,
) -> dict[str, float]:
    """Every full-reference metric, flattened into one dict (band-depth keys: BD_<feature>_r)."""
    row = {
        "SAM_deg": sam(reference, fused), "ERGAS": ergas(reference, fused, ratio),
        "RMSE": rmse(reference, fused), "PSNR_dB": psnr(reference, fused),
        "SSIM": ssim(reference, fused), "Q": q_index(reference, fused),
        "CC": cc(reference, fused), "sCC": scc(reference, fused),
    }
    for key, values in band_depth_agreement(reference, fused, wavelengths_nm).items():
        row[f"BD_{key}_r"] = values["r"]
        row[f"BD_{key}_rmse"] = values["rmse"]
    return row
