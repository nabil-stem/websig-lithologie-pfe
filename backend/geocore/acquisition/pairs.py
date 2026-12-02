"""EMIT-first scene selection: rank EMIT granules, then gather Sentinel-2 dates for a composite.

Practice requested by the supervisor (meeting of 2026-12-01) instead of a weighted score:

1. **EMIT first.** A granule is *eligible* when it covers at least ``min_emit_coverage`` % of the
   query area (the catalogue search already caps clouds). Eligible granules come first, sorted by
   coverage (rounded to 1 %), then by cloud cover; nothing is summed with arbitrary weights.
2. **Sentinel-2 window.** Every Sentinel-2 acquisition date within ±``window_days`` of the EMIT
   time is kept (all MGRS tiles of each date). With fewer than ``min_s2_dates`` dates (default 2:
   passes are ~5 days apart, so ±5 days normally brackets EMIT) the window widens to
   ±``max_window_days``. At most ``max_s2_dates`` dates (the nearest) are kept: the
   composite records per pixel which dates it used in a 16-bit mask.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

from shapely.geometry import box, shape
from shapely.ops import unary_union

from .cmr_emit import EmitGranule, parse_datetime, validate_bbox
from .stac_s2 import S2Item

MAX_S2_DATES = 16  # one bit per date in the composite's uint16 provenance mask


@dataclass
class ScenePair:
    emit_id: str
    s2_ids: list[str]           # every tile of every kept date, chronological then by id
    s2_dates: list[str]         # kept UTC dates (YYYY-MM-DD), chronological
    window_days: float          # half-width of the window actually used
    gap_hours: float            # |Δt| between EMIT and the nearest Sentinel-2 acquisition
    emit_cloud: float | None
    emit_coverage_pct: float    # share of the query area covered by the EMIT footprint
    s2_cloud_max: float | None
    coverage_pct: float         # query area covered by EMIT and at least one Sentinel-2 date
    eligible: bool              # EMIT coverage ≥ min_emit_coverage


def _geometry(footprint: dict):
    if not footprint:
        return None
    geometry = shape(footprint)
    return geometry if geometry.is_valid else geometry.buffer(0)


def _pair_coverage(granule: EmitGranule, items: list[S2Item], bbox) -> float:
    """% of the query bbox covered by both the EMIT footprint and the union of S2 footprints.

    Without bbox the exact value is unknowable from per-scene percentages, so the upper bound
    min(EMIT coverage, largest per-date sum of S2 coverages capped at 100) is used.
    """
    if bbox is None:
        per_date: dict[str, float] = defaultdict(float)
        for item in items:
            per_date[parse_datetime(item.datetime).date().isoformat()] += item.coverage_pct
        s2_estimate = min(100.0, max(per_date.values(), default=0.0))
        return float(min(granule.coverage_pct, s2_estimate))
    query = box(*validate_bbox(bbox))
    emit_shape = _geometry(granule.footprint)
    s2_shapes = [geometry for item in items if (geometry := _geometry(item.footprint))]
    if emit_shape is None or not s2_shapes:
        return 0.0
    common = emit_shape.intersection(unary_union(s2_shapes)).intersection(query)
    return float(min(100.0, 100.0 * common.area / query.area))


def _within(gaps: dict[str, float], days: float) -> list[str]:
    return [day for day, gap in gaps.items() if gap <= days * 24.0]


def _rank_key(pair: ScenePair):
    cloud = math.inf if pair.emit_cloud is None else pair.emit_cloud
    return (not pair.eligible, -round(pair.emit_coverage_pct), cloud, pair.gap_hours,
            pair.emit_id)


def recommend_pairs(
    emit: list[EmitGranule], s2: list[S2Item], *, bbox=None, min_emit_coverage: float = 80.0,
    window_days: float = 5.0, max_window_days: float = 10.0, min_s2_dates: int = 2,
    max_s2_dates: int = MAX_S2_DATES,
) -> list[ScenePair]:
    """One recommendation per EMIT granule that has Sentinel-2 data within ±max_window_days.

    Order: eligible granules first, then EMIT coverage (desc, 1 % steps), EMIT clouds (asc,
    unknown last), gap to the nearest S2 acquisition, emit_id. ``bbox`` (W S E N) gives an exact
    joint coverage.
    """
    if not 0 < window_days <= max_window_days:
        raise ValueError("window_days must satisfy 0 < window_days <= max_window_days")
    if not 1 <= max_s2_dates <= MAX_S2_DATES:
        raise ValueError(f"max_s2_dates must be between 1 and {MAX_S2_DATES}")
    by_date: dict[str, list[S2Item]] = defaultdict(list)
    for item in s2:
        by_date[parse_datetime(item.datetime).date().isoformat()].append(item)
    pairs = []
    for granule in emit:
        emit_time = parse_datetime(granule.datetime).timestamp()
        # Gap of a date = nearest of its tiles (tiles of one pass differ by seconds).
        gaps = {day: min(abs(parse_datetime(i.datetime).timestamp() - emit_time)
                         for i in items) / 3600.0
                for day, items in by_date.items()}
        used, days = window_days, _within(gaps, window_days)
        if len(days) < min_s2_dates and max_window_days > window_days:
            used, days = max_window_days, _within(gaps, max_window_days)
        if not days:
            continue
        days = sorted(sorted(days, key=lambda day: (gaps[day], day))[:max_s2_dates])
        items = sorted((i for day in days for i in by_date[day]),
                       key=lambda i: (parse_datetime(i.datetime).date().isoformat(), i.id))
        clouds = [i.cloud_cover for i in items if i.cloud_cover is not None]
        pairs.append(ScenePair(
            emit_id=granule.id, s2_ids=[i.id for i in items], s2_dates=days,
            window_days=float(used), gap_hours=min(gaps[day] for day in days),
            emit_cloud=granule.cloud_cover, emit_coverage_pct=float(granule.coverage_pct),
            s2_cloud_max=max(clouds) if clouds else None,
            coverage_pct=_pair_coverage(granule, items, bbox),
            eligible=granule.coverage_pct >= min_emit_coverage,
        ))
    pairs.sort(key=_rank_key)
    return pairs
