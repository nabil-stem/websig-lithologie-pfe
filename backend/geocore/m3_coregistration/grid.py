"""North-up common-grid geometry, without raster I/O."""

from dataclasses import dataclass

import numpy as np


def snap_bounds(
    bounds: tuple[float, float, float, float], step: float
) -> tuple[float, float, float, float]:
    """Snap (xmin, ymin, xmax, ymax) outward to multiples of step."""
    if not np.isfinite(step) or step <= 0:
        raise ValueError("step must be finite and positive")
    if len(bounds) != 4 or not np.isfinite(bounds).all():
        raise ValueError("bounds must contain four finite coordinates")
    xmin, ymin, xmax, ymax = bounds
    if xmin >= xmax or ymin >= ymax:
        raise ValueError("bounds must have positive width and height")
    return (
        float(np.floor(xmin / step) * step),
        float(np.floor(ymin / step) * step),
        float(np.ceil(xmax / step) * step),
        float(np.ceil(ymax / step) * step),
    )


@dataclass(frozen=True)
class CommonGrid:
    """North-up grid in a projected CRS whose coordinates are in metres."""

    crs: str
    x_min: float
    y_max: float
    resolution_m: float
    width: int
    height: int

    @property
    def transform(self) -> tuple[float, float, float, float, float, float]:
        """Return (a,b,c,d,e,f): x=a*col+b*row+c, y=d*col+e*row+f."""
        return (self.resolution_m, 0.0, self.x_min, 0.0, -self.resolution_m, self.y_max)


def common_grid_from_bounds(
    bounds_projected: tuple[float, float, float, float],
    crs: str,
    resolution_m: float = 60.0,
) -> CommonGrid:
    """Build the smallest outward-snapped grid covering projected bounds."""
    xmin, ymin, xmax, ymax = snap_bounds(bounds_projected, resolution_m)
    return CommonGrid(
        crs, xmin, ymax, resolution_m,
        int(round((xmax - xmin) / resolution_m)),
        int(round((ymax - ymin) / resolution_m)),
    )
