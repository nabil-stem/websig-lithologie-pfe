"""Cloud-free Sentinel-2 temporal composite around an EMIT acquisition.

All Sentinel-2 L2A dates chosen by :func:`geocore.acquisition.pairs.recommend_pairs` are read on
one 10 m grid. Each pixel of each date is kept only when its scene classification (SCL) is a
clear-ground class; the kept values are then combined per pixel and per band by the median
(default: robust to a cloud edge missed by SCL) or the mean.

Memory stays bounded: bands are read in groups that fit ``memory_budget_mb`` (all at once for a
small area, one at a time for a very large one), plus one boolean clear mask per date.

Traceability: ``stack.quality`` is a uint16 bitmask, bit ``i`` set when ``dates[i]`` contributed
to the pixel (``0`` = no clear observation: the pixel is nodata).
"""

from __future__ import annotations

import logging
import warnings
from collections import defaultdict
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Literal

import numpy as np

from geocore.io.scene import RasterStack
from geocore.io.sentinel2 import S2_FUSION_BANDS
from geocore.m3_coregistration import S2_BANDS

from .cmr_emit import parse_datetime
from .pairs import MAX_S2_DATES
from .stac_s2 import Progress, S2Item, read_s2_window

logger = logging.getLogger(__name__)

# SCL classes rejected: 0 nodata, 1 saturated/defective, 3 cloud shadow, 8 cloud (medium
# probability), 9 cloud (high probability), 10 thin cirrus, 11 snow/ice. Kept: 2 dark area,
# 4 vegetation, 5 bare soil, 6 water, 7 unclassified.
SCL_REJECTED = (0, 1, 3, 8, 9, 10, 11)
ROW_CHUNK = 512

Method = Literal["median", "mean"]


@dataclass
class CompositeResult:
    stack: RasterStack            # quality = uint16 date bitmask (bit i ↔ dates[i])
    dates: list[str]              # UTC days, chronological
    items_by_date: dict[str, list[S2Item]]
    clear_fraction: list[float]   # per date: clear pixels / grid pixels
    covered_fraction: float       # grid pixels with ≥ 1 clear observation
    method: str


def group_by_date(items: Sequence[S2Item]) -> dict[str, list[S2Item]]:
    """Items grouped by UTC acquisition day (all MGRS tiles of one pass), chronological."""
    groups: dict[str, list[S2Item]] = defaultdict(list)
    for item in items:
        groups[parse_datetime(item.datetime).date().isoformat()].append(item)
    return {day: sorted(groups[day], key=lambda i: i.id) for day in sorted(groups)}


def _reduce(cube: np.ndarray, method: Method, out: np.ndarray) -> None:
    """nanmedian / nanmean over axis 0, by row chunks to bound the temporary copies."""
    reducer = np.nanmedian if method == "median" else np.nanmean
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)   # all-NaN pixels stay NaN
        for row in range(0, cube.shape[1], ROW_CHUNK):
            out[row:row + ROW_CHUNK] = reducer(cube[:, row:row + ROW_CHUNK], axis=0)


def composite_s2(
    items: Sequence[S2Item],
    bounds_wgs84,
    *,
    method: Method = "median",
    bands: Sequence[str] = S2_FUSION_BANDS,
    crs: str | None = None,
    resolution_m: float = 10.0,
    progress: Progress | None = None,
    opener: Callable[[str], object] | None = None,
    max_retries: int = 3,
    date_threads: int = 4,
    memory_budget_mb: float = 512.0,
) -> CompositeResult:
    """Per-pixel cloud-free composite of every date in ``items`` on one projected grid.

    ``crs`` defaults to the EPSG of the first item (pass the one of the date nearest to EMIT).
    A date without SCL cannot be cloud-masked: it is kept whole and a warning is logged.
    Bands are read in groups sized so that ``dates × group × rows × cols`` float32 values fit in
    ``memory_budget_mb`` (at least one band per group): small areas take two rounds of reads.
    """
    if method not in ("median", "mean"):
        raise ValueError("method must be 'median' or 'mean'")
    groups = group_by_date(items)
    if not groups:
        raise ValueError("items must contain at least one Sentinel-2 item")
    if len(groups) > MAX_S2_DATES:
        raise ValueError(f"At most {MAX_S2_DATES} dates per composite (got {len(groups)})")
    bands = list(bands)
    dates = list(groups)
    crs = crs or f"EPSG:{next(iter(groups.values()))[0].epsg}"
    total = len(bands) * len(dates)
    done = 0

    def read_all(chunk: list[str], with_scl: bool) -> list[RasterStack]:
        """``chunk`` of every date, dates in parallel (each read is itself multi-threaded)."""
        nonlocal done

        def read(day: str) -> RasterStack:
            return read_s2_window(groups[day], bounds_wgs84, crs=crs, resolution_m=resolution_m,
                                  bands=chunk, opener=opener, max_retries=max_retries,
                                  read_threads=8, include_scl=with_scl)

        stacks: list[RasterStack] = []
        with ThreadPoolExecutor(max(1, min(date_threads, len(dates)))) as pool:
            for stack in pool.map(read, dates):
                stacks.append(stack)
                done += len(chunk)
                if progress:
                    progress(0.97 * done / total, "sentinel2",
                             f"Composite : {done}/{total} bandes × dates lues")
        return stacks

    def combine(stacks: list[RasterStack], chunk: list[str], offset: int) -> None:
        cube = np.full((len(dates), height, width), np.nan, dtype=np.float32)
        for band in range(len(chunk)):
            for index, stack in enumerate(stacks):
                cube[index] = np.where(clear[index], stack.data[band], np.nan)
            _reduce(cube, method, data[offset + band])

    # Pass 1: first band + SCL of every date → clear masks and the common grid.
    first = read_all(bands[:1], with_scl=True)
    template = first[0]
    _, height, width = template.data.shape
    clear = np.zeros((len(dates), height, width), dtype=bool)
    for index, (day, stack) in enumerate(zip(dates, first, strict=True)):
        if stack.data.shape != template.data.shape or stack.transform != template.transform:
            raise RuntimeError(f"Grid mismatch for Sentinel-2 date {day}")
        has_data = np.isfinite(stack.data[0])
        if stack.quality is None:
            logger.warning("Sentinel-2 date %s has no SCL: kept without cloud masking", day)
            clear[index] = has_data
        else:
            clear[index] = has_data & ~np.isin(stack.quality, SCL_REJECTED)
    data = np.full((len(bands), height, width), np.nan, dtype=np.float32)
    combine(first, bands[:1], 0)
    del first

    # Remaining bands, as many per round as the memory budget allows.
    per_band = len(dates) * height * width * 4 / 2**20
    step = max(1, int(memory_budget_mb // max(per_band, 1e-9)))
    for offset in range(1, len(bands), step):
        chunk = bands[offset:offset + step]
        combine(read_all(chunk, with_scl=False), chunk, offset)

    weights = (np.uint16(1) << np.arange(len(dates), dtype=np.uint16))[:, None, None]
    mask = (clear.astype(np.uint16) * weights).sum(axis=0, dtype=np.uint16)
    covered = mask > 0
    data[:, ~covered] = np.nan
    pixels = float(height * width)
    if progress:
        progress(1.0, "sentinel2", f"Composite {method} de {len(dates)} date(s)")
    stack = replace(
        template, data=data, band_names=bands,
        wavelengths_nm=np.array([S2_BANDS[band][0] for band in bands], dtype=float),
        fwhm_nm=np.array([S2_BANDS[band][1] for band in bands], dtype=float),
        good=np.ones(len(bands), dtype=bool), quality=mask,
    )
    return CompositeResult(
        stack=stack, dates=dates, items_by_date=groups,
        clear_fraction=[float(c.sum()) / pixels for c in clear],
        covered_fraction=float(covered.sum()) / pixels, method=method,
    )

