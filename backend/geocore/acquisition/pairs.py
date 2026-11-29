"""Rank EMIT / Sentinel-2 acquisition pairs for co-registration."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from shapely.geometry import box, shape
from shapely.ops import unary_union

from .cmr_emit import EmitGranule, parse_datetime, validate_bbox
from .stac_s2 import S2Item


@dataclass
class ScenePair:
    emit_id: str
    s2_ids: list[str]
    gap_hours: float
    emit_cloud: float | None
    s2_cloud_max: float | None
    coverage_pct: float
    score: float  # lower is better


def _geometry(footprint: dict):
    if not footprint:
        return None
    geometry = shape(footprint)
    return geometry if geometry.is_valid else geometry.buffer(0)


def _pair_coverage(granule: EmitGranule, group: list[S2Item], bbox) -> float:
    """% of the query bbox covered by both the EMIT footprint and the union of S2 footprints.

    Without bbox the exact value is unknowable from per-scene percentages, so the upper bound
    min(EMIT coverage, sum of S2 coverages capped at 100) is used.
    """
    s2_estimate = min(100.0, sum(item.coverage_pct for item in group))
    if bbox is None:
        return float(min(granule.coverage_pct, s2_estimate))
    query = box(*validate_bbox(bbox))
    emit_shape = _geometry(granule.footprint)
    s2_shapes = [geometry for item in group if (geometry := _geometry(item.footprint))]
    if emit_shape is None or not s2_shapes:
        return 0.0
    common = emit_shape.intersection(unary_union(s2_shapes)).intersection(query)
    return float(min(100.0, 100.0 * common.area / query.area))


def recommend_pairs(
    emit: list[EmitGranule], s2: list[S2Item], *, max_gap_days: float = 5, bbox=None,
) -> list[ScenePair]:
    """For each EMIT granule pick the S2 acquisition date (UTC day, all its MGRS tiles) with the
    smallest |Δt| ≤ max_gap_days, score it and sort ascending (ties: emit_id).

    score = gap_hours/24 + emit_cloud/20 + s2_cloud_max/20 + (100 - coverage_pct)/10, unknown
    clouds counting as 0. ``bbox`` (optional, W S E N) gives an exact joint coverage.
    """
    groups: dict[str, list[tuple[S2Item, float]]] = defaultdict(list)
    for item in s2:
        moment = parse_datetime(item.datetime)
        groups[moment.date().isoformat()].append((item, moment.timestamp()))
    max_gap_hours = max_gap_days * 24.0
    pairs = []
    for granule in emit:
        emit_time = parse_datetime(granule.datetime).timestamp()
        best = None
        for day in sorted(groups):
            gap_hours = min(abs(stamp - emit_time) for _, stamp in groups[day]) / 3600.0
            if gap_hours <= max_gap_hours and (best is None or gap_hours < best[0]):
                best = (gap_hours, day)
        if best is None:
            continue
        gap_hours, day = best
        group = sorted((item for item, _ in groups[day]), key=lambda item: item.id)
        clouds = [item.cloud_cover for item in group if item.cloud_cover is not None]
        s2_cloud_max = max(clouds) if clouds else None
        coverage = _pair_coverage(granule, group, bbox)
        score = (gap_hours / 24.0 + (granule.cloud_cover or 0.0) / 20.0
                 + (s2_cloud_max or 0.0) / 20.0 + (100.0 - coverage) / 10.0)
        pairs.append(ScenePair(
            emit_id=granule.id, s2_ids=[item.id for item in group], gap_hours=gap_hours,
            emit_cloud=granule.cloud_cover, s2_cloud_max=s2_cloud_max,
            coverage_pct=coverage, score=score,
        ))
    pairs.sort(key=lambda pair: (pair.score, pair.emit_id))
    return pairs
