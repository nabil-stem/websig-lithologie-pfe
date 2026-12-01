"""In-memory M3 registration and honest residual-dispersion reporting."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .model import ShiftModel, apply_shift, fit_model, residual_rmse_px, rmse_px, select_model
from .windows import ProgressCallback, filter_windows, measure_windows


@dataclass
class RegistrationResult:
    """Result with d defined by moving(p+d)==reference(p); dy>0 south, dx>0 east."""

    model: ShiftModel
    corrected: np.ndarray
    measurements: pd.DataFrame
    report: dict


def register_grids(
    reference: np.ndarray, moving: np.ndarray, *, resolution_m: float,
    fc: float | None = 0.15, size_px: int = 128, stride_px: int = 64,
    upsample: int = 100, min_valid: float = 0.95, r_min: float = 0.5,
    mad_k: float = 3.0, min_gain: float = 0.20, holdout: bool = True,
    progress: ProgressCallback | None = None,
) -> RegistrationResult:
    """Fit d: moving(p+d)==reference(p); dy>0 south, dx>0 east (pixels).

    Before/after RMSE uses remeasured displacements on the same reliable windows,
    as in recalage.py. Holdout scores a separate fit on checkerboard fit windows;
    the returned production model uses all reliable windows.
    """
    if not np.isfinite(resolution_m) or resolution_m <= 0:
        raise ValueError("resolution_m must be finite and positive")
    resolution_m = float(resolution_m)

    def notify(value: float, step: str, message: str) -> None:
        if progress:
            progress(value, step, message)

    def before_progress(value: float, _step: str, message: str) -> None:
        notify(0.4 * value, "windows_before", message)

    def after_progress(value: float, _step: str, message: str) -> None:
        notify(0.6 + 0.4 * value, "windows_after", message)

    measurements = measure_windows(
        reference, moving, size_px, stride_px, fc, upsample, min_valid, before_progress,
    )
    measurements["reliable"] = filter_windows(measurements, r_min, mad_k)
    row_index = np.rint((measurements["row_center_px"] - size_px / 2) / stride_px).astype(int)
    col_index = np.rint((measurements["col_center_px"] - size_px / 2) / stride_px).astype(int)
    measurements["split"] = np.where((row_index + col_index) % 2 == 0, "fit", "holdout")
    reliable = measurements.loc[measurements["reliable"]]
    if reliable.empty:
        raise ValueError("no reliable textured windows available for registration")
    notify(0.4, "model", "Ajustement du modèle")
    model, selection = select_model(reliable, min_gain)
    limitations = [
        "RMSE = dispersion of per-window phase-correlation shifts, not check-point accuracy",
        "Overlapping windows are spatially dependent; holdout is not independent ground truth",
        "Upsampling HSI does not create spatial detail at the finer grid resolution",
    ]
    holdout_report = None
    if holdout:
        fit = reliable.loc[reliable["split"] == "fit"]
        validation = reliable.loc[reliable["split"] == "holdout"]
        if min(len(fit), len(validation)) < 3:
            limitations.append("Holdout unavailable: fewer than 3 reliable windows on either side")
        else:
            try:
                fit_only_model = fit_model(fit, model.kind)
                error = residual_rmse_px(fit_only_model, validation)
                holdout_report = {
                    "fit_windows": int(len(fit)), "holdout_windows": int(len(validation)),
                    "holdout_residual_px": error, "holdout_residual_m": error * resolution_m,
                }
                # Score BOTH candidate models on unseen windows so the parsimony choice can be
                # defended (an affine kept on in-sample gain alone may be over-fitted).
                by_kind = {}
                for kind in ("translation", "affine"):
                    try:
                        by_kind[kind] = residual_rmse_px(fit_model(fit, kind), validation)
                    except ValueError:
                        by_kind[kind] = None
                holdout_report["residual_px_by_model"] = by_kind
                if (model.kind == "affine" and by_kind["translation"] is not None
                        and by_kind["affine"] is not None
                        and by_kind["affine"] >= by_kind["translation"]):
                    limitations.append(
                        "Affine model not better than translation on holdout windows: "
                        "possible over-fitting, prefer translation"
                    )
            except ValueError:
                limitations.append("Holdout unavailable: fit windows do not constrain the model")
    else:
        limitations.append("Holdout validation disabled")
    notify(0.5, "correction", "Correction par interpolation bilinéaire")
    corrected = apply_shift(moving, model)
    after = measure_windows(
        reference, corrected, size_px, stride_px, fc, upsample, min_valid, after_progress,
    )
    comparison = reliable.merge(
        after, on=["row_center_px", "col_center_px"], suffixes=("_before", "_after"),
    ).dropna(subset=["dy_px_after", "dx_px_after", "r_after"])
    if comparison.empty:
        raise ValueError("no common measured windows remain after correction")
    before_error = rmse_px(comparison["dy_px_before"], comparison["dx_px_before"])
    after_error = rmse_px(comparison["dy_px_after"], comparison["dx_px_after"])
    dy, dx = (float(v) for v in model.evaluate(reference.shape[0] / 2, reference.shape[1] / 2))
    std_error_px = 0.0
    if len(reliable) > 1:
        std_error_px = float(
            np.hypot(reliable["dy_px"].std(), reliable["dx_px"].std()) / np.sqrt(len(reliable))
        )
    else:
        limitations.append("A single reliable window cannot estimate displacement dispersion")
    measured_count = int(measurements["dy_px"].notna().sum())
    report = {
        "method": {
            "algorithm": "Hann-windowed Gaussian-weighted phase correlation"
            if fc is not None else "Hann-windowed unweighted phase correlation",
            "fc_cycles_per_px": float(fc) if fc is not None else None,
            "window_px": int(size_px), "stride_px": int(stride_px), "upsample": int(upsample),
            "min_valid": float(min_valid), "r_min": float(r_min), "mad_k": float(mad_k),
        },
        "convention": "shift d means moving(p + d) == reference(p); "
                      "dy>0 = south, dx>0 = east (pixels)",
        "grid": {"rows": int(reference.shape[0]), "cols": int(reference.shape[1]),
                 "resolution_m": float(resolution_m)},
        "windows": {"total": int(len(measurements)), "measured": measured_count,
                    "reliable": int(len(reliable)),
                    "rejected": int(measured_count - len(reliable))},
        "model": {"kind": model.kind, "coef_dy": model.coef_dy.tolist(),
                  "coef_dx": model.coef_dx.tolist(), "selection": selection},
        "shift_at_center": {"dy_px": dy, "dx_px": dx, "north_m": -dy * resolution_m,
                            "east_m": dx * resolution_m,
                            "std_error_m": std_error_px * resolution_m},
        "rmse": {"before_px": before_error, "after_px": after_error,
                 "before_m": before_error * resolution_m, "after_m": after_error * resolution_m,
                 "windows_compared": int(len(comparison))},
        "holdout": holdout_report,
        "correlation_mean": {"before": float(comparison["r_before"].mean()),
                             "after": float(comparison["r_after"].mean())},
        "limitations": limitations,
    }
    notify(1.0, "windows_after", "Décalage mesuré, fusion du cube en cours")
    return RegistrationResult(model, corrected, measurements, report)
