"""Threshold sweep of the M4 pipeline against ground truth (same code path as production)."""

from __future__ import annotations

import json
from pathlib import Path

from app.schemas.segmentation import SegmentationParams
from app.services.segmentation_pipeline import run_pipeline
from geocore.m4_segmentation.calibration import evaluate_points, recommend, spatial_block_split
from geocore.m4_segmentation.seeds import Seed


def calibrate(
    cube_dir: Path, truth: list[Seed], *, thresholds_deg=(1.5, 2.0, 2.5, 3.0, 4.0, 5.0),
    absorption_options=(True, False), method: str = "region_growing", block_m: float = 500.0,
    seed_fraction: float = 0.5, min_coverage: float = 0.5, base_params: dict | None = None,
) -> dict:
    cog = cube_dir / "fused_cube.tif"
    meta = json.loads((cube_dir / "fused_cube_bands.json").read_text("utf-8"))
    seeds, validation, split = spatial_block_split(
        truth, crs=meta["crs"], block_m=block_m, seed_fraction=seed_fraction)
    rows = []
    for absorption in absorption_options:
        for deg in thresholds_deg:
            params = SegmentationParams(**{
                **(base_params or {}), "method": method, "sam_threshold_deg": deg,
                "absorption_validation": absorption}).model_dump()
            res = run_pipeline(cog, meta, seeds, params, extent_points=validation)
            ev = evaluate_points(res.labels, res.names, res.win.transform, res.win.crs, validation)
            rows.append({"sam_threshold_deg": deg, "absorption_validation": absorption,
                         "resolution_m": res.win.resolution_m, **ev})
            if method == "random_walker":
                break   # the SAM threshold does not apply to Random Walker
    best = recommend(rows, min_coverage=min_coverage)
    return {
        "split": split, "n_seeds": len(seeds), "n_validation": len(validation),
        "block_m": block_m, "min_coverage": min_coverage, "rows": rows,
        "recommended": None if best is None else {
            "sam_threshold_deg": best["sam_threshold_deg"],
            "absorption_validation": best["absorption_validation"],
            "macro_f1": best["macro_f1"], "coverage": best["coverage"]},
    }
