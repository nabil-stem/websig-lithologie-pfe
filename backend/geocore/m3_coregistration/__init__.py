"""Pure in-memory M3 registration; moving(p+d)==reference(p), dy>0 south, dx>0 east."""

from .engine import RegistrationResult, register_grids
from .fusion import FusionResult, fuse_to_cog
from .grid import CommonGrid, common_grid_from_bounds, snap_bounds
from .grid_build import CoGridded, build_common_grids
from .model import ShiftModel, apply_shift, fit_model, residual_rmse_px, rmse_px, select_model
from .phase_corr import phase_correlation, prepare, whiten
from .synth_bands import S2_BANDS, synthesize_band
from .windows import ProgressCallback, filter_windows, measure_windows

__all__ = [
    "CoGridded", "FusionResult", "build_common_grids", "fuse_to_cog",
    "S2_BANDS", "CommonGrid", "ProgressCallback", "RegistrationResult", "ShiftModel",
    "apply_shift", "common_grid_from_bounds", "filter_windows", "fit_model", "measure_windows",
    "phase_correlation", "prepare", "register_grids", "residual_rmse_px", "rmse_px",
    "select_model", "snap_bounds", "synthesize_band", "whiten",
]
