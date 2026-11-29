"""Calibration metrics for Module 4 against ground-truth points (drill holes, mapped outcrops).

Two things matter for an honest score:
1. **Spatial blocking.** Neighbouring pixels are strongly autocorrelated: if seeds and
   validation points come from the same outcrop, scores are inflated. Points are grouped in
   `block_m` × `block_m` cells; whole cells go either to seeds or to validation, never both.
2. **Coverage.** Region growing leaves pixels unlabelled on purpose: precision and recall are
   reported together with the fraction of validation points that received a label.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence

import numpy as np
from pyproj import Transformer
from rasterio import Affine

from .seeds import Seed

UNLABELLED = "non classé"
OUTSIDE = "hors fenêtre"


def spatial_block_split(
    points: Sequence[Seed], *, crs: str = "EPSG:32629", block_m: float = 500.0,
    seed_fraction: float = 0.5, rng_seed: int = 0,
) -> tuple[list[Seed], list[Seed], dict]:
    """Split points per class into (seeds, validation) by whole spatial blocks."""
    if not 0 < seed_fraction < 1 or block_m <= 0:
        raise ValueError("seed_fraction dans ]0, 1[ et block_m > 0")
    to_xy = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    rng = np.random.default_rng(rng_seed)
    by_class: dict[str, dict[tuple[int, int], list[Seed]]] = defaultdict(lambda: defaultdict(list))
    for p in points:
        x, y = to_xy.transform(p.lon, p.lat)
        by_class[p.class_name][(math.floor(x / block_m), math.floor(y / block_m))].append(p)
    seeds, validation, info = [], [], {}
    for name in sorted(by_class):
        blocks = list(by_class[name].values())
        order = rng.permutation(len(blocks))
        total = sum(len(b) for b in blocks)
        taken = 0
        cls_seeds, cls_val = [], []
        for i in order:
            # Seeds until the fraction is reached, but always keep ≥ 1 block for validation.
            if taken < seed_fraction * total and len(cls_seeds) < total and i != order[-1]:
                cls_seeds += blocks[i]
                taken += len(blocks[i])
            else:
                cls_val += blocks[i]
        if len(blocks) == 1:          # a single block cannot be split spatially
            half = max(1, len(blocks[0]) // 2)
            cls_seeds, cls_val = blocks[0][:half], blocks[0][half:]
        info[name] = {"blocks": len(blocks), "seeds": len(cls_seeds), "validation": len(cls_val),
                      "spatially_independent": len(blocks) > 1}
        seeds += cls_seeds
        validation += cls_val
    return seeds, validation, info


def evaluate_points(
    labels: np.ndarray, class_names: list[str], transform, crs: str, points: Sequence[Seed],
) -> dict:
    """Confusion matrix and per-class precision / recall / F1 at validation points."""
    inverse = ~Affine(*transform)
    to_xy = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    truth_classes = sorted({p.class_name for p in points})
    predicted_names = list(class_names) + [UNLABELLED, OUTSIDE]
    confusion = {t: dict.fromkeys(predicted_names, 0) for t in truth_classes}
    for p in points:
        col, row = inverse @ to_xy.transform(p.lon, p.lat)
        r, c = math.floor(row), math.floor(col)
        if not (0 <= r < labels.shape[0] and 0 <= c < labels.shape[1]):
            pred = OUTSIDE
        else:
            code = int(labels[r, c])
            pred = class_names[code - 1] if code > 0 else UNLABELLED
        confusion[p.class_name][pred] = confusion[p.class_name].get(pred, 0) + 1

    per_class = {}
    inside = sum(sum(v for k, v in row.items() if k != OUTSIDE) for row in confusion.values())
    labelled = sum(sum(v for k, v in row.items() if k not in (OUTSIDE, UNLABELLED))
                   for row in confusion.values())
    correct = sum(confusion[t].get(t, 0) for t in truth_classes)
    for name in truth_classes:
        tp = confusion[name].get(name, 0)
        support = sum(v for k, v in confusion[name].items() if k != OUTSIDE)
        predicted = sum(confusion[t].get(name, 0) for t in truth_classes)
        precision = tp / predicted if predicted else None
        recall = tp / support if support else None
        f1 = (2 * precision * recall / (precision + recall)
              if precision and recall else 0.0 if support else None)
        # Olofsson et al. (2014) vocabulary: user's accuracy = precision (commission error),
        # producer's accuracy = recall (omission error), each with a 95 % Wilson interval.
        per_class[name] = {"support": support, "tp": tp, "precision": precision,
                           "recall": recall, "f1": f1,
                           "users_accuracy_ci95": wilson_ci(tp, predicted),
                           "producers_accuracy_ci95": wilson_ci(tp, support)}
    f1s = [v["f1"] for v in per_class.values() if v["f1"] is not None]
    accuracy = correct / labelled if labelled else None
    return {
        "confusion": confusion,
        "per_class": per_class,
        "macro_f1": float(np.mean(f1s)) if f1s else None,
        "accuracy_on_labelled": accuracy,
        "accuracy_ci95": wilson_ci(correct, labelled),
        "coverage": labelled / inside if inside else 0.0,
        "points_inside": inside,
        "meets_target": None if accuracy is None else bool(accuracy >= TARGET_OVERALL_ACCURACY),
    }


# Provisional success criterion (ADR-003): overall accuracy ≥ 0.85 on spatially independent
# validation points; reference: 0.92 reported for 4 waste-rock classes with PRISMA at Benguerir.
TARGET_OVERALL_ACCURACY = 0.85


def wilson_ci(successes: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95 % Wilson score interval for a proportion (robust for small samples and p near 0/1)."""
    if n <= 0:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4))


def recommend(rows: list[dict], *, min_coverage: float = 0.5) -> dict | None:
    """Best macro-F1 among settings that label at least `min_coverage` of the validation points."""
    eligible = [r for r in rows if r["macro_f1"] is not None and r["coverage"] >= min_coverage]
    if not eligible:
        return None
    return max(eligible, key=lambda r: (round(r["macro_f1"], 3), r["coverage"]))
