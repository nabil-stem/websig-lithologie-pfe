"""Least-squares displacement fields and single-pass bilinear correction."""

from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd
from scipy.ndimage import map_coordinates


@dataclass
class ShiftModel:
    """d with moving(p+d)==reference(p); dy>0 south, dx>0 east (pixels).

    Affine coefficients are c0 + c1*col/100 + c2*row/100.
    """

    kind: Literal["translation", "affine"]
    coef_dy: np.ndarray
    coef_dx: np.ndarray

    def evaluate(self, rows, cols) -> tuple[np.ndarray, np.ndarray]:
        """Return dy,dx where moving(p+d)==reference(p); dy>0 south, dx>0 east."""
        rows, cols = np.broadcast_arrays(np.asarray(rows, dtype=float), cols)
        if self.kind == "translation":
            return np.full(rows.shape, self.coef_dy[0]), np.full(rows.shape, self.coef_dx[0])
        return tuple(
            coef[0] + coef[1] * cols / 100 + coef[2] * rows / 100
            for coef in (self.coef_dy, self.coef_dx)
        )


def fit_model(m: pd.DataFrame, kind: Literal["translation", "affine"]) -> ShiftModel:
    """Fit d with moving(p+d)==reference(p); dy>0 south, dx>0 east (pixels)."""
    if kind not in ("translation", "affine"):
        raise ValueError("kind must be translation or affine")
    values = m[["col_center_px", "row_center_px", "dy_px", "dx_px"]].to_numpy(float)
    if not len(values) or not np.isfinite(values).all():
        raise ValueError("fitting requires finite, nonempty window measurements")
    design = np.ones((len(values), 1))
    if kind == "affine":
        design = np.column_stack([design, values[:, :2] / 100])
    if np.linalg.matrix_rank(design) < design.shape[1]:
        raise ValueError("window positions do not constrain the requested model")
    coefficients = np.linalg.lstsq(design, values[:, 2:], rcond=None)[0]
    return ShiftModel(kind, coefficients[:, 0], coefficients[:, 1])


def rmse_px(dy, dx) -> float:
    """Root mean squared vector magnitude (not per-axis RMSE), in pixels."""
    dy, dx = np.broadcast_arrays(np.asarray(dy, dtype=float), np.asarray(dx, dtype=float))
    if not dy.size or not np.isfinite(dy).all() or not np.isfinite(dx).all():
        raise ValueError("RMSE requires finite nonempty vectors")
    return float(np.sqrt(np.mean(dy**2 + dx**2)))


def residual_rmse_px(model: ShiftModel, m: pd.DataFrame) -> float:
    """RMSE of measured minus predicted displacement on the supplied windows."""
    dy, dx = model.evaluate(m["row_center_px"].to_numpy(), m["col_center_px"].to_numpy())
    return rmse_px(m["dy_px"].to_numpy() - dy, m["dx_px"].to_numpy() - dx)


def select_model(
    reliable: pd.DataFrame, min_gain: float = 0.20, min_windows: int = 10,
) -> tuple[ShiftModel, dict]:
    """Select d, moving(p+d)==reference(p); dy>0 south, dx>0 east (pixels).

    Keep translation unless affine is constrained, has enough windows and gains at
    least min_gain in residual vector RMSE. Unavailable affine scores use a finite
    translation-score fallback; reason identifies this case.
    """
    if not 0 <= min_gain <= 1 or min_windows < 3:
        raise ValueError("invalid model-selection thresholds")
    translation = fit_model(reliable, "translation")
    translation_error = residual_rmse_px(translation, reliable)
    affine = None
    affine_error = translation_error
    try:
        affine = fit_model(reliable, "affine")
        affine_error = residual_rmse_px(affine, reliable)
    except ValueError:
        pass
    gain = 1 - affine_error / translation_error if translation_error > 1e-12 else 0.0
    chosen = translation
    if affine is None:
        reason = "Affine is not constrained by the window positions; translation retained"
    elif len(reliable) < min_windows:
        reason = f"Fewer than {min_windows} reliable windows; translation retained"
    elif translation_error <= 1e-12:
        reason = "Translation already has zero residual dispersion"
    elif gain >= min_gain:
        chosen = affine
        reason = f"Affine residual gain meets the {100 * min_gain:g}% threshold"
    else:
        reason = f"Affine residual gain below {100 * min_gain:g}%; translation retained"
    return chosen, {
        "translation_residual_px": translation_error,
        "affine_residual_px": affine_error,
        "affine_gain_pct": float(100 * gain),
        "chosen": chosen.kind,
        "reason": reason,
    }


def apply_shift(image: np.ndarray, model: ShiftModel) -> np.ndarray:
    """Sample moving at p+d(p); dy>0 south, dx>0 east; outside pixels become NaN."""
    image = np.asarray(image, dtype=float)
    if image.ndim != 2:
        raise ValueError("image must be 2-D")
    rows, cols = np.indices(image.shape, dtype=float)
    dy, dx = model.evaluate(rows, cols)
    return map_coordinates(image, [rows + dy, cols + dx], order=1, mode="constant", cval=np.nan)
