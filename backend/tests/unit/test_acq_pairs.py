"""recommend_pairs: nearest-date grouping across MGRS tiles, scoring and ordering."""

import pytest

from geocore.acquisition.cmr_emit import EmitGranule
from geocore.acquisition.pairs import recommend_pairs
from geocore.acquisition.stac_s2 import S2Item

BBOX = (-7.0, 32.0, -6.0, 33.0)


def _poly(west, south, east, north):
    return {"type": "Polygon", "coordinates": [[
        [west, south], [east, south], [east, north], [west, north], [west, south]]]}


def _emit(granule_id, when, cloud, coverage, footprint=None):
    return EmitGranule(id=granule_id, datetime=when, cloud_cover=cloud,
                       footprint=footprint or _poly(*BBOX), coverage_pct=coverage,
                       data_url=None, size_bytes=None, checksum=None, checksum_algorithm=None)


def _s2(item_id, when, cloud, coverage, footprint):
    return S2Item(id=item_id, datetime=when, cloud_cover=cloud, footprint=footprint,
                  coverage_pct=coverage, epsg=32629, mgrs=item_id[4:9],
                  boa_offset_applied=True, processing_baseline="05.09", assets={})


S2 = [
    # 2023-11-27: two MGRS tiles (west / east halves of the bbox) from the same pass.
    _s2("S2A_29SNR_20231127_0_L2A", "2023-11-27T11:13:40.000Z", 2.0, 50.0,
        _poly(-7.0, 32.0, -6.5, 33.0)),
    _s2("S2A_29SPR_20231127_0_L2A", "2023-11-27T11:13:55.000Z", 8.0, 50.0,
        _poly(-6.5, 32.0, -6.0, 33.0)),
    # 2023-11-22: a single tile, clear sky.
    _s2("S2B_29SNR_20231122_0_L2A", "2023-11-22T11:13:45Z", 0.0, 50.0,
        _poly(-7.0, 32.0, -6.5, 33.0)),
]


def test_nearest_date_groups_all_tiles_and_scores():
    emit = [_emit("EMIT_A", "2023-11-27T14:00:54Z", 0.0, 100.0)]
    (pair,) = recommend_pairs(emit, S2, bbox=BBOX)
    assert pair.emit_id == "EMIT_A"
    assert pair.s2_ids == ["S2A_29SNR_20231127_0_L2A", "S2A_29SPR_20231127_0_L2A"]
    assert pair.gap_hours == pytest.approx((2 * 3600 + 46 * 60 + 59) / 3600)  # nearest tile time
    assert pair.s2_cloud_max == 8.0 and pair.emit_cloud == 0.0
    assert pair.coverage_pct == pytest.approx(100.0)
    expected = pair.gap_hours / 24 + 0 / 20 + 8.0 / 20 + 0 / 10
    assert pair.score == pytest.approx(expected)


def test_ordering_gap_limit_and_coverage_fallback():
    emit = [
        _emit("EMIT_FAR", "2023-12-15T14:00:00Z", 0.0, 100.0),  # > 5 days from any S2 → dropped
        _emit("EMIT_CLOUDY", "2023-11-27T14:00:00Z", 60.0, 100.0),
        _emit("EMIT_CLEAR", "2023-11-22T14:00:00Z", 0.0, 100.0),
        _emit("EMIT_HALF", "2023-11-26T14:00:00Z", 0.0, 40.0),
    ]
    pairs = recommend_pairs(emit, S2)  # no bbox: min(EMIT coverage, sum of S2 coverages)
    # CLOUDY 0.12 + 3 + 0.4 + 0 < CLEAR 0.12 + 0 + 0 + 5 < HALF 0.88 + 0 + 0.4 + 6
    assert [pair.emit_id for pair in pairs] == ["EMIT_CLOUDY", "EMIT_CLEAR", "EMIT_HALF"]
    cloudy, clear, half = pairs
    assert clear.s2_ids == ["S2B_29SNR_20231122_0_L2A"] and clear.coverage_pct == 50.0
    assert half.s2_ids[0].endswith("20231127_0_L2A") and half.coverage_pct == 40.0
    assert half.gap_hours == pytest.approx((21 * 3600 + 13 * 60 + 40) / 3600)
    assert cloudy.score == pytest.approx(cloudy.gap_hours / 24 + 60 / 20 + 8 / 20)
    assert [pair.score for pair in pairs] == sorted(pair.score for pair in pairs)
    assert recommend_pairs(emit[:1], S2, max_gap_days=30)[0].s2_ids[0].endswith("20231127_0_L2A")


def test_unknown_clouds_and_empty_inputs():
    s2 = [_s2("S2A_29SNR_20231127_0_L2A", "2023-11-27T11:13:40Z", None, 100.0, _poly(*BBOX))]
    (pair,) = recommend_pairs([_emit("E", "2023-11-27T14:00:00Z", None, 100.0)], s2, bbox=BBOX)
    assert pair.emit_cloud is None and pair.s2_cloud_max is None
    assert pair.score == pytest.approx(pair.gap_hours / 24)
    assert recommend_pairs([], s2) == [] and recommend_pairs([_emit("E", "2023-11-27T14:00Z",
                                                                    0, 100)], []) == []
