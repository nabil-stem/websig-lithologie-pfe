"""Sliding-window measurements and robust correlation/MAD filtering."""

from collections.abc import Callable

import numpy as np
import pandas as pd

from .phase_corr import phase_correlation

ProgressCallback = Callable[[float, str, str], None]
_COLUMNS = [
    "row_center_px", "col_center_px", "valid_fraction", "dy_px", "dx_px", "quality", "r",
]


def measure_windows(
    reference: np.ndarray, moving: np.ndarray, size_px: int = 128, stride_px: int = 64,
    fc: float | None = 0.15, upsample: int = 100, min_valid: float = 0.95,
    progress: ProgressCallback | None = None,
) -> pd.DataFrame:
    """Measure d where moving(p+d)==reference(p); dy>0 south, dx>0 east (pixels).

    Only full windows are used. Invalid or textureless windows retain NaN measurements.
    r is the Pearson correlation before correction, as in the reference implementation.
    """
    reference, moving = np.asarray(reference), np.asarray(moving)
    if reference.ndim != 2 or reference.shape != moving.shape:
        raise ValueError("reference and moving must be same-shaped 2-D arrays")
    if any(not isinstance(v, (int, np.integer)) for v in (size_px, stride_px)):
        raise ValueError("size_px and stride_px must be integers")
    if size_px < 2 or stride_px < 1 or not 0 <= min_valid <= 1:
        raise ValueError("invalid window size, stride or valid fraction")
    rows = range(0, reference.shape[0] - size_px + 1, stride_px)
    cols = range(0, reference.shape[1] - size_px + 1, stride_px)
    total = len(rows) * len(cols)
    records = []
    if progress:
        progress(0.0, "windows_before", "Mesure des fenêtres")
    for row in rows:
        for col in cols:
            ref = reference[row:row + size_px, col:col + size_px]
            mov = moving[row:row + size_px, col:col + size_px]
            valid = np.isfinite(ref) & np.isfinite(mov)
            record = dict.fromkeys(_COLUMNS, np.nan)
            record.update(row_center_px=row + size_px / 2, col_center_px=col + size_px / 2,
                          valid_fraction=float(valid.mean()))
            if valid.any() and valid.mean() >= min_valid:
                ref_values, mov_values = ref[valid], mov[valid]
                if np.std(ref_values) > 0 and np.std(mov_values) > 0:
                    dy, dx, quality = phase_correlation(
                        np.where(valid, ref, np.nan), np.where(valid, mov, np.nan), fc, upsample,
                    )
                    record.update(dy_px=dy, dx_px=dx, quality=quality,
                                  r=float(np.corrcoef(ref_values, mov_values)[0, 1]))
            records.append(record)
            if progress:
                progress(len(records) / total, "windows_before", "Mesure des fenêtres")
    return pd.DataFrame(records, columns=_COLUMNS, dtype=float)


def filter_windows(
    m: pd.DataFrame, r_min: float = 0.5, mad_k: float = 3.0, mad_floor_px: float = 0.02,
) -> pd.Series:
    """Reject nonfinite/low-r windows then sequentially apply the baseline scaled 3-MAD."""
    if not -1 <= r_min <= 1 or not np.isfinite(mad_k) or mad_k <= 0:
        raise ValueError("invalid correlation threshold or MAD multiplier")
    if not np.isfinite(mad_floor_px) or mad_floor_px <= 0:
        raise ValueError("mad_floor_px must be finite and positive")
    reliable = pd.Series(
        np.isfinite(m[["dy_px", "dx_px", "r"]]).all(axis=1) & (m["r"] >= r_min),
        index=m.index, dtype=bool,
    )
    for axis in ("dy_px", "dx_px"):
        values = m.loc[reliable, axis]
        if values.empty:
            break
        median = float(values.median())
        mad = max(1.4826 * float(np.median(np.abs(values - median))), mad_floor_px)
        reliable &= np.abs(m[axis] - median) <= mad_k * mad
    return reliable
