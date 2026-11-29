"""Field validation: sampling plan design rules and Olofsson et al. (2014) estimators."""

import numpy as np
import pytest
from pyproj import Transformer

from geocore.m4_segmentation.field_validation import (
    UNCLASSIFIED,
    Observation,
    assess,
    parse_observations,
    plan_csv,
    plan_gpx,
    sample_plan,
)

CRS = "EPSG:32629"
TO_LL = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)


def _ll(transform, row, col):
    a, _, c, _, e, f = transform
    return TO_LL.transform(c + a * (col + 0.5), f + e * (row + 0.5))


def test_olofsson_2014_worked_example():
    """Table 8 of Olofsson et al. (2014), areas scaled ÷1000 (1 ha pixels): OA 0.947 ± 0.018,
    deforestation area 235 086 ± 68 418 ha → 235.086 ± 68.418 ha here."""
    names = ["Déforestation", "Gain", "Forêt stable", "Non-forêt stable"]
    areas = [200, 150, 3200, 6450]
    counts = [[66, 0, 5, 4], [0, 55, 8, 12], [1, 0, 153, 11], [2, 1, 9, 313]]
    labels = np.concatenate([np.full(n, code, "uint8") for code, n in enumerate(areas, 1)])[None]
    transform = (100.0, 0.0, 600_000.0, 0.0, -100.0, 3_600_000.0)
    first_col = np.cumsum([0] + areas)
    obs = []
    for i, row in enumerate(counts):
        for j, n in enumerate(row):
            for k in range(n):
                lon, lat = _ll(transform, 0, first_col[i] + k % areas[i])
                obs.append(Observation(f"p{i}{j}{k}", lon, lat, names[j], 0))
    out = assess(labels, names, transform, CRS, obs)
    assert out["n_points"] == 640
    assert out["overall_accuracy_area_weighted"] == pytest.approx(0.9465, abs=5e-4)
    lo, hi = out["overall_accuracy_area_weighted_ci95"]
    assert (hi - lo) / 2 == pytest.approx(0.018, abs=1e-3)
    d = out["per_class"]["Déforestation"]
    assert d["estimated_area_ha"] == pytest.approx(235.086, abs=0.01)
    assert d["estimated_area_ci95_ha"] == pytest.approx(68.418, abs=0.05)
    assert d["users_accuracy"] == pytest.approx(0.88) and d["producers_accuracy"] == \
        pytest.approx(0.75, abs=0.005)
    assert out["meets_target"] is True
    assert any("Non classé" in w for w in out["warnings"])


def _map():
    labels = np.zeros((200, 200), "uint8")
    labels[10:100, 10:100] = 1
    labels[120:190, 20:180] = 2
    return labels, ["Phosphate", "Marne / argile"], (10.0, 0, 600_000.0, 0, -10.0, 3_600_000.0)


def test_sampling_plan_respects_buffer_distances_and_seeds():
    labels, names, t = _map()
    seed = _ll(t, 50, 50)
    plan = sample_plan(labels, names, t, CRS, [seed], per_class=8, min_distance_m=120,
                       boundary_buffer_m=30)
    pts = plan["points"]
    assert [s["points"] for s in plan["strata"]] == [8, 8, 8]
    assert {p["stratum"] for p in pts} == {"Phosphate", "Marne / argile", UNCLASSIFIED}
    to_xy = Transformer.from_crs("EPSG:4326", CRS, always_xy=True)
    xy = np.array([to_xy.transform(p["lon"], p["lat"]) for p in pts])
    dist = np.sqrt(((xy[:, None] - xy[None]) ** 2).sum(-1))
    assert dist[np.triu_indices(len(xy), 1)].min() >= 119.9
    assert np.sqrt(((xy - np.array(to_xy.transform(*seed))) ** 2).sum(1)).min() >= 119.9
    for p, (x, y) in zip(pts, xy, strict=True):          # ≥ 30 m inside its stratum
        col, row = int((x - 600_000) // 10), int((3_600_000 - y) // 10)
        code = {"Phosphate": 1, "Marne / argile": 2, UNCLASSIFIED: 0}[p["stratum"]]
        assert (labels[row - 3:row + 4, col - 3:col + 4] == code).all()
    again = sample_plan(labels, names, t, CRS, [seed], per_class=8)
    assert again["points"] == pts                          # deterministic for a given seed
    assert plan_csv(pts).decode("utf-8-sig").splitlines()[0].startswith("point;classe_")
    assert plan_gpx(pts, "plan").count(b"<wpt ") == len(pts)


def test_nodata_is_neither_sampled_nor_weighted_as_unclassified():
    """Mask value 0 means both « Non classé » and nodata (outside the ROI polygon): with the
    valid-data mask, no point lands in nodata and its area does not inflate W(Non classé)."""
    labels, names, t = _map()
    valid = np.ones(labels.shape, bool)
    valid[:, 150:] = False                                  # e.g. outside the drawn polygon
    labels[:, 150:] = 0
    plan = sample_plan(labels, names, t, CRS, per_class=15, min_distance_m=60, valid=valid)
    to_xy = Transformer.from_crs("EPSG:4326", CRS, always_xy=True)
    for p in plan["points"]:
        x, _ = to_xy.transform(p["lon"], p["lat"])
        assert (x - 600_000) // 10 < 150 - 3               # inside data, ≥ 30 m from its edge
    unclassified = next(s for s in plan["strata"] if s["name"] == UNCLASSIFIED)
    assert unclassified["area_px"] == int(((labels == 0) & valid).sum())

    inside = Observation("in", *_ll(t, 5, 5), UNCLASSIFIED, 2)
    nodata = Observation("out", *_ll(t, 5, 180), UNCLASSIFIED, 3)
    phos = Observation("ph", *_ll(t, 50, 50), "Phosphate", 4)
    out = assess(labels, names, t, CRS, [inside, nodata, phos], valid=valid)
    assert out["n_points"] == 2 and out["points_outside"] == ["out"]
    assert out["per_class"][UNCLASSIFIED]["mapped_area_ha"] == pytest.approx(
        ((labels == 0) & valid).sum() * 0.01)


def test_too_small_stratum_is_reported():
    labels, names, t = _map()
    plan = sample_plan(labels, names, t, CRS, per_class=200, min_distance_m=200)
    assert plan["warnings"] and plan["strata"][0]["points"] < 200


def test_filled_form_round_trip_with_lambert_and_aliases():
    labels, names, t = _map()
    pts = sample_plan(labels, names, t, CRS, per_class=3)["points"]
    text = plan_csv(pts).decode("utf-8-sig").splitlines()
    rows = [text[0]]
    for i, line in enumerate(text[1:]):
        cells = line.split(";")
        cells[6] = ["phosphate", "MARNE/ARGILE", ""][i % 3]   # case/accents/spacing tolerant
        if i == 0:
            cells[2] = cells[3] = ""                            # Lambert only
        rows.append(";".join(cells))
    rows.append("V-999;;abc;def;;;Phosphate;;;;")
    obs, errors, unvisited = parse_observations("\n".join(rows))
    assert len(obs) == 6 and unvisited == 3 and errors[0]["line"] == len(rows)
    out = assess(labels, names, t, CRS, obs)
    assert out["field_classes"][:2] == ["Phosphate", "Marne / argile"]
    assert out["n_points"] == 6


def test_missing_observed_column_is_a_clear_error():
    with pytest.raises(ValueError, match="classe_observee"):
        parse_observations("point;lon;lat\nV-1;-7;32\n")
