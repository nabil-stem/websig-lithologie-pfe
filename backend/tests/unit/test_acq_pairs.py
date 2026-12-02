"""recommend_pairs: EMIT-first ranking, Sentinel-2 date window (±5 → ±10 days), coverage."""

import pytest

from geocore.acquisition.cmr_emit import EmitGranule
from geocore.acquisition.pairs import recommend_pairs
from geocore.acquisition.stac_s2 import S2Item

BBOX = (-7.0, 32.0, -6.0, 33.0)
WEST, EAST = (-7.0, 32.0, -6.5, 33.0), (-6.5, 32.0, -6.0, 33.0)


def _poly(west, south, east, north):
    return {"type": "Polygon", "coordinates": [[
        [west, south], [east, south], [east, north], [west, north], [west, south]]]}


def _emit(granule_id, when, cloud, coverage, footprint=None):
    return EmitGranule(id=granule_id, datetime=when, cloud_cover=cloud,
                       footprint=footprint or _poly(*BBOX), coverage_pct=coverage,
                       data_url=None, size_bytes=None, checksum=None, checksum_algorithm=None)


def _s2(tile, day, cloud=0.0, half=WEST, hour="11:13:40"):
    item_id = f"S2A_{tile}_{day.replace('-', '')}_0_L2A"
    return S2Item(id=item_id, datetime=f"{day}T{hour}Z", cloud_cover=cloud,
                  footprint=_poly(*half), coverage_pct=50.0, epsg=32629, mgrs=tile,
                  boa_offset_applied=True, processing_baseline="05.09", assets={})


# Two tiles per pass (west / east halves of the bbox), passes every 5 days + one 9 days later.
S2 = [
    _s2("29SNR", "2023-11-17", 1.0), _s2("29SPR", "2023-11-17", 3.0, EAST),
    _s2("29SNR", "2023-11-22", 0.0), _s2("29SPR", "2023-11-22", 0.0, EAST),
    _s2("29SNR", "2023-11-27", 2.0), _s2("29SPR", "2023-11-27", 8.0, EAST, "11:13:55"),
    _s2("29SNR", "2023-12-06", 0.0),
]


def test_window_keeps_every_date_and_tile_within_five_days():
    emit = [_emit("EMIT_A", "2023-11-22T14:00:00Z", 0.0, 100.0)]
    (pair,) = recommend_pairs(emit, S2, bbox=BBOX)
    # 11-17 is 5 d 2 h 46 min away: outside the ±5 d window.
    assert pair.s2_dates == ["2023-11-22", "2023-11-27"]
    assert pair.window_days == 5.0 and len(pair.s2_ids) == 4
    assert pair.s2_ids[:2] == ["S2A_29SNR_20231122_0_L2A", "S2A_29SPR_20231122_0_L2A"]
    assert pair.gap_hours == pytest.approx((2 * 3600 + 46 * 60 + 20) / 3600)
    assert pair.s2_cloud_max == 8.0 and pair.coverage_pct == pytest.approx(100.0)
    assert pair.eligible and pair.emit_coverage_pct == 100.0


def test_window_widens_to_ten_days_when_too_few_dates():
    # ±5 d around 11-30 20:00 only reaches 11-27 (3.4 d) → widen: 12-06 (5.6 d), 11-22 (8.4 d).
    emit = [_emit("EMIT_B", "2023-11-30T20:00:00Z", 0.0, 100.0)]
    (pair,) = recommend_pairs(emit, S2, bbox=BBOX)
    assert pair.window_days == 10.0
    assert pair.s2_dates == ["2023-11-22", "2023-11-27", "2023-12-06"]
    (narrow,) = recommend_pairs(emit, S2, bbox=BBOX, min_s2_dates=1)
    assert narrow.window_days == 5.0 and narrow.s2_dates == ["2023-11-27"]
    (nearest,) = recommend_pairs(emit, S2, bbox=BBOX, max_s2_dates=2)
    assert nearest.s2_dates == ["2023-11-27", "2023-12-06"]    # 2 nearest, chronological


def test_emit_first_ranking_without_weighted_score():
    emit = [
        _emit("EMIT_FAR", "2024-03-01T14:00:00Z", 0.0, 100.0),    # no S2 within 10 d → dropped
        _emit("EMIT_PARTIAL", "2023-11-22T14:00:00Z", 0.0, 60.0),  # below 80 % → last
        _emit("EMIT_CLOUDY", "2023-11-27T14:00:00Z", 9.0, 99.6),   # rounds to 100 %
        _emit("EMIT_CLEAR", "2023-11-21T14:00:00Z", 2.0, 100.0),
        _emit("EMIT_UNKNOWN", "2023-11-23T14:00:00Z", None, 100.0),
        _emit("EMIT_95", "2023-11-24T14:00:00Z", 0.0, 95.0),
    ]
    pairs = recommend_pairs(emit, S2)
    assert [p.emit_id for p in pairs] == [
        "EMIT_CLEAR", "EMIT_CLOUDY", "EMIT_UNKNOWN", "EMIT_95", "EMIT_PARTIAL"]
    assert [p.eligible for p in pairs] == [True, True, True, True, False]
    # Without bbox: min(EMIT coverage, best per-date sum of S2 coverages) = min(60, 100).
    assert pairs[-1].coverage_pct == 60.0
    assert recommend_pairs(emit, S2, min_emit_coverage=50)[-1].eligible


def test_tie_on_coverage_and_clouds_prefers_the_closest_sentinel2():
    emit = [_emit("EMIT_Y", "2023-11-25T14:00:00Z", 0.0, 100.0),
            _emit("EMIT_X", "2023-11-22T12:00:00Z", 0.0, 100.0)]
    assert [p.emit_id for p in recommend_pairs(emit, S2)] == ["EMIT_X", "EMIT_Y"]


def test_validation_and_empty_inputs():
    emit = [_emit("E", "2023-11-27T14:00:00Z", None, 100.0)]
    with pytest.raises(ValueError):
        recommend_pairs(emit, S2, window_days=12, max_window_days=10)
    with pytest.raises(ValueError):
        recommend_pairs(emit, S2, max_s2_dates=17)
    assert recommend_pairs([], S2) == [] and recommend_pairs(emit, []) == []
