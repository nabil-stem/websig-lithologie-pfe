"""Calibrate the M4 thresholds on ground truth (drill holes / mapped outcrops).

Example (from backend/, real cube produced by a coregistration job):
    .venv/Scripts/python.exe scripts/calibrate_m4.py --cube-dir ../data/jobs/<job_id> \
        --truth verite_terrain.csv --crs EPSG:26191 --out calibration_khouribga.json

The CSV is the same format as the seed import (X;Y;Sondage;Faciès …). Points are split by spatial
blocks into seeds and validation; every SAM threshold is run with and without the SWIR validation,
and the best macro-F1 with coverage ≥ --min-coverage is recommended.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.calibration import calibrate  # noqa: E402
from geocore.m4_segmentation.seeds import parse_seed_csv  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--cube-dir", type=Path, required=True)
    ap.add_argument("--truth", type=Path, required=True)
    ap.add_argument("--crs", default="EPSG:26191")
    ap.add_argument("--thresholds", default="1.5,2,2.5,3,4,5")
    ap.add_argument("--method", default="region_growing",
                    choices=["region_growing", "random_walker"])
    ap.add_argument("--block-m", type=float, default=500.0)
    ap.add_argument("--seed-fraction", type=float, default=0.5)
    ap.add_argument("--min-coverage", type=float, default=0.5)
    ap.add_argument("--out", type=Path, default=Path("calibration.json"))
    a = ap.parse_args()

    raw = a.truth.read_bytes()
    text = next((raw.decode(e) for e in ("utf-8-sig", "cp1252") if _decodes(raw, e)), "")
    truth, errors = parse_seed_csv(text, crs=a.crs)
    for e in errors:
        print(f"  ligne {e['line']} ignorée : {e['error']}")
    if not truth:
        print("Aucun point de vérité terrain exploitable.")
        return 1
    thresholds = [float(t) for t in a.thresholds.split(",")]
    result = calibrate(a.cube_dir, truth, thresholds_deg=thresholds, method=a.method,
                       block_m=a.block_m, seed_fraction=a.seed_fraction,
                       min_coverage=a.min_coverage)
    print(f"\n{result['n_seeds']} graines / {result['n_validation']} points de validation "
          f"(blocs de {a.block_m:.0f} m)")
    for name, s in result["split"].items():
        flag = "" if s["spatially_independent"] else "  ⚠ un seul bloc : non indépendant"
        print(f"  {name:<22} graines {s['seeds']:>3}  validation {s['validation']:>3}{flag}")
    print("\n  SAM°  SWIR  F1 macro  exactitude  couverture")
    for r in result["rows"]:
        f1 = "  —  " if r["macro_f1"] is None else f"{r['macro_f1']:.3f}"
        acc = "  —  " if r["accuracy_on_labelled"] is None else f"{r['accuracy_on_labelled']:.3f}"
        print(f"  {r['sam_threshold_deg']:>4}  {'oui' if r['absorption_validation'] else 'non':>4}"
              f"   {f1:>6}     {acc:>6}     {r['coverage']:.2f}")
    best = result["recommended"] or "aucun réglage n'atteint la couverture minimale"
    print("\nRecommandation :", best)
    a.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), "utf-8")
    print("Rapport :", a.out)
    return 0


def _decodes(raw: bytes, encoding: str) -> bool:
    try:
        raw.decode(encoding)
        return True
    except UnicodeDecodeError:
        return False


if __name__ == "__main__":
    raise SystemExit(main())
