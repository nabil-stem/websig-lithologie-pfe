"""C4 — Random Forest, SVM and XGBoost under random vs spatial cross-validation.

For every dataset × feature set × CV protocol × training-size regime × classifier × fold, the
classifier is trained on the (capped) training pixels of the fold and scored on the fold's test
pixels: overall accuracy (OA), average accuracy (AA, mean per-class recall), Cohen's kappa,
macro-F1 and per-class F1; the confusion matrix is stored too.

Leakage rules (nothing is fitted on test pixels):

* SVM: ``StandardScaler`` + RBF ``SVC`` in one pipeline; C and gamma are chosen by an inner 3-fold
  CV *inside the training pixels only* (inner folds grouped by spatial block under the spatial
  protocols), on at most ``SVM_GRID_MAX`` training pixels, then refitted on the whole training set.
* RF / XGBoost: fixed hyper-parameters chosen a priori (no tuning at all), no scaling needed.
* Band depths (continuum-removed depths of the geologist's absorption features) are a fixed
  per-pixel transform of the spectrum — nothing is fitted, so they cannot leak.

Compute budget: test pixels are subsampled to at most ``MAX_TEST`` per fold (uniform, seeded; the
same subset for every classifier and regime). Regimes cap the training pixels per class at 10, 30,
100 or 1000; only RF also runs with *all* training pixels (see ``PLAN``).

Results are appended to ``results/metrics_folds.csv`` as they come, so an interrupted run resumes
where it stopped. ``--summarise`` rebuilds ``results/summary.csv`` and the confusion matrices.

Run from ``lab/``::

    .venv/Scripts/python.exe classification/run_classifiers.py            # everything (~45 min on a shared CPU)
    .venv/Scripts/python.exe classification/run_classifiers.py --datasets indian_pines --classifiers rf
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, cohen_kappa_score, confusion_matrix, f1_score, recall_score
from sklearn.model_selection import GridSearchCV, StratifiedGroupKFold, StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import LabelEncoder, StandardScaler
from sklearn.svm import SVC
from xgboost import XGBClassifier

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))   # lab/ → `common`
sys.path.insert(0, str(HERE))

from common import datasets  # noqa: E402
from geocore.m4_segmentation.spectral_features import FEATURES, band_depth  # noqa: E402
from spatial_cv import (  # noqa: E402
    LabelledPixels,
    block_ids,
    cap_per_class,
    fold_diagnostics,
    labelled_pixels,
    random_stratified_folds,
    spatial_block_folds,
)

RESULTS = HERE / "results"
SEED = 0
N_FOLDS = 5
MAX_CLASS = 16          # largest class id over the three benchmarks
MAX_TEST = 5000          # test pixels scored per fold (uniform subsample)
SVM_GRID_MAX = 1500      # training pixels used by the SVM inner grid search
SVM_GRID = {"svc__C": [1, 10, 100, 1000, 10000], "svc__gamma": [0.1, 1.0, 10.0]}  # gamma × 1/n_features
REGIMES: dict[str, int | None] = {"10": 10, "30": 30, "100": 100, "1000": 1000, "tous": None}
FEW = ["10", "30", "100", "1000"]

# Experiment plan: (feature set, protocols, regimes, classifiers). The CLI options filter it.
# * main grid: 3 classifiers × {random, spatial} × 4 regimes on the spectra;
# * "tous" (all training pixels, up to 43 000) only for RF: SVM (~1 min/fit) and XGBoost
#   (~75 s/fit on Salinas) would multiply the run time for a regime our sites will never have;
# * the buffer variant on the rich regimes; band depths under the spatial protocol only.
PLAN = [
    ("spectre", ["random", "spatial"], FEW, ["rf", "svm", "xgb"]),
    ("spectre", ["random", "spatial", "spatial_buffer"], ["tous"], ["rf"]),
    ("spectre", ["spatial_buffer"], ["1000"], ["rf", "svm", "xgb"]),
    ("spectre+BD", ["spatial"], FEW, ["rf", "svm", "xgb"]),
]


@dataclass(frozen=True)
class DatasetConfig:
    loader: str
    classes: list[int] | None     # None = all labelled classes
    block_size: int               # spatial CV tile side, pixels (≈ 1/12 of the shorter image side)
    buffer: int                   # pixels removed around test tiles (≈ block/4)
    class_names: list[str]


CONFIGS = {
    # Classic 9-class subset (classes ≥ 400 px): Alfalfa, Grass-mowed and Oats (20–46 px) each sit in
    # one or two tiles, so a spatial fold would test them with no training pixel at all.
    "indian_pines": DatasetConfig("indian_pines", [2, 3, 5, 6, 8, 10, 11, 12, 14], 12, 3, [
        "Alfalfa", "Corn-notill", "Corn-mintill", "Corn", "Grass-pasture", "Grass-trees",
        "Grass-pasture-mowed", "Hay-windrowed", "Oats", "Soybean-notill", "Soybean-mintill",
        "Soybean-clean", "Wheat", "Woods", "Bldg-Grass-Trees-Drives", "Stone-Steel-Towers"]),
    "salinas": DatasetConfig("salinas", None, 18, 5, [
        "Brocoli_weeds_1", "Brocoli_weeds_2", "Fallow", "Fallow_rough_plow", "Fallow_smooth",
        "Stubble", "Celery", "Grapes_untrained", "Soil_vinyard_develop", "Corn_senesced_weeds",
        "Lettuce_4wk", "Lettuce_5wk", "Lettuce_6wk", "Lettuce_7wk", "Vinyard_untrained",
        "Vinyard_vertical_trellis"]),
    "pavia_university": DatasetConfig("pavia_university", None, 28, 7, [
        "Asphalt", "Meadows", "Gravel", "Trees", "Painted_metal", "Bare_soil", "Bitumen",
        "Self-blocking_bricks", "Shadows"]),
}
PROTOCOLS = ("random", "spatial", "spatial_buffer")
CLASSIFIERS = ("rf", "svm", "xgb")


# --------------------------------------------------------------------------- data
def load(name: str) -> tuple[LabelledPixels, dict[str, np.ndarray], np.ndarray]:
    """Labelled pixels, feature matrices per feature set, and the class list."""
    cfg = CONFIGS[name]
    scene = getattr(datasets, cfg.loader)()
    pixels = labelled_pixels(scene.labels, cfg.classes)
    spectra = scene.cube[pixels.rows, pixels.cols].astype(np.float32)
    features = {"spectre": spectra}
    if scene.has_swir:
        depths = np.stack([band_depth(scene.wavelengths_nm, spectra.astype(np.float64), f)
                           for f in FEATURES.values()], axis=1).astype(np.float32)
        assert np.isfinite(depths).all()
        features["spectre+BD"] = np.hstack([spectra, depths])
    return pixels, features, np.unique(pixels.y)


def make_folds(name: str, pixels: LabelledPixels, protocol: str):
    cfg = CONFIGS[name]
    if protocol == "random":
        return random_stratified_folds(pixels.y, N_FOLDS, SEED)
    buffer = cfg.buffer if protocol == "spatial_buffer" else 0
    return spatial_block_folds(pixels, N_FOLDS, cfg.block_size, buffer, SEED)


def test_subset(test: np.ndarray, fold: int) -> np.ndarray:
    if len(test) <= MAX_TEST:
        return test
    return np.sort(np.random.default_rng(1000 + fold).choice(test, MAX_TEST, replace=False))


# --------------------------------------------------------------------------- classifiers
def fit_predict(clf: str, x_tr, y_tr, x_te, groups_tr, spatial: bool, seed: int) -> tuple[np.ndarray, dict]:
    """Train on (x_tr, y_tr) only, predict x_te. Returns predictions and chosen hyper-parameters."""
    if clf == "rf":
        model = RandomForestClassifier(n_estimators=300, max_features="sqrt", n_jobs=-1, random_state=seed)
        model.fit(x_tr, y_tr)
        return model.predict(x_te), {}

    if clf == "xgb":
        enc = LabelEncoder().fit(y_tr)
        model = XGBClassifier(n_estimators=300, max_depth=6, learning_rate=0.1, subsample=0.8,
                              colsample_bytree=0.5, tree_method="hist", n_jobs=16, random_state=seed)
        model.fit(x_tr, enc.transform(y_tr))
        return enc.inverse_transform(model.predict(x_te)), {}

    if clf == "svm":
        n_feat = x_tr.shape[1]
        grid = {"svc__C": SVM_GRID["svc__C"], "svc__gamma": [g / n_feat for g in SVM_GRID["svc__gamma"]]}
        # Inner search on a class-balanced subset of the TRAINING pixels only.
        per_class = max(3, SVM_GRID_MAX // len(np.unique(y_tr)))
        sub = cap_per_class(np.arange(len(y_tr)), y_tr, per_class, seed)
        n_groups = len(np.unique(groups_tr[sub]))
        if spatial and n_groups >= 3:
            inner = StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=seed)
        else:
            inner = StratifiedKFold(n_splits=3, shuffle=True, random_state=seed)
        search = GridSearchCV(make_pipeline(StandardScaler(), SVC(kernel="rbf")), grid, cv=inner,
                              scoring="accuracy", n_jobs=-1, refit=False)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")      # inner folds may miss a class: harmless here
            search.fit(x_tr[sub], y_tr[sub], groups=groups_tr[sub])
        best = search.best_params_
        model = make_pipeline(StandardScaler(), SVC(kernel="rbf", C=best["svc__C"], gamma=best["svc__gamma"]))
        model.fit(x_tr, y_tr)
        return model.predict(x_te), {"C": best["svc__C"], "gamma_x_nfeat": round(best["svc__gamma"] * n_feat, 3)}

    raise ValueError(clf)


def scores(y_true, y_pred, classes) -> dict:
    present = np.unique(y_true)
    per_class = f1_score(y_true, y_pred, labels=classes, average=None, zero_division=0)
    out = {
        "OA": accuracy_score(y_true, y_pred),
        "AA": recall_score(y_true, y_pred, labels=present, average="macro", zero_division=0),
        "kappa": cohen_kappa_score(y_true, y_pred),
        "macro_F1": f1_score(y_true, y_pred, labels=present, average="macro", zero_division=0),
    }
    f1 = dict(zip(classes.tolist(), per_class))
    for c in range(1, MAX_CLASS + 1):            # fixed columns: the CSV mixes datasets
        out[f"F1_{c}"] = f1[c] if c in f1 and c in present else np.nan
    return out


# --------------------------------------------------------------------------- experiment loop
KEY = ["dataset", "features", "protocol", "regime", "classifier", "fold"]


def run(datasets_: list[str], feature_sets: list[str] | None, protocols: list[str], regimes: list[str],
        classifiers: list[str]) -> None:
    RESULTS.mkdir(exist_ok=True)
    out_csv = RESULTS / "metrics_folds.csv"
    done = set()
    if out_csv.exists():
        prev = pd.read_csv(out_csv, usecols=KEY, dtype=str)
        done = set(map(tuple, prev.values.tolist()))
    diag_rows = []

    for name in datasets_:
        pixels, features, classes = load(name)
        cfg = CONFIGS[name]
        groups = block_ids(pixels.rows, pixels.cols, pixels.shape, cfg.block_size)
        print(f"\n=== {name}: {len(pixels.y)} labelled px, {len(classes)} classes, "
              f"features {[(k, v.shape[1]) for k, v in features.items()]}", flush=True)
        fold_cache = {}
        for fset, plan_protocols, plan_regimes, plan_classifiers in PLAN:
            if fset not in features or (feature_sets and fset not in feature_sets):
                continue
            x = features[fset]
            for protocol in [p for p in plan_protocols if p in protocols]:
                if protocol not in fold_cache:
                    fold_cache[protocol] = make_folds(name, pixels, protocol)
                    for d in fold_diagnostics(fold_cache[protocol], pixels.y):
                        diag_rows.append({"dataset": name, "protocol": protocol, **d,
                                          "test_classes_missing_in_train": json.dumps(d["test_classes_missing_in_train"])})
                folds = fold_cache[protocol]
                for regime in [r for r in plan_regimes if r in regimes]:
                    for clf in [c for c in plan_classifiers if c in classifiers]:
                        for k, fold in enumerate(folds):
                            key = (name, fset, protocol, regime, clf, str(k))
                            if key in done:
                                continue
                            train = cap_per_class(fold.train, pixels.y, REGIMES[regime], SEED + k)
                            test = test_subset(fold.test, k)
                            t0 = time.perf_counter()
                            pred, params = fit_predict(clf, x[train], pixels.y[train], x[test], groups[train],
                                                       protocol != "random", SEED + k)
                            elapsed = time.perf_counter() - t0
                            row = dict(zip(KEY, key)) | scores(pixels.y[test], pred, classes) | {
                                "n_train": len(train), "n_test": len(test), "seconds": round(elapsed, 2),
                                "params": json.dumps(params),
                                "confusion": json.dumps(confusion_matrix(pixels.y[test], pred, labels=classes).tolist()),
                            }
                            pd.DataFrame([row]).to_csv(out_csv, mode="a", header=not out_csv.exists(), index=False)
                            print(f"{name:16s} {fset:10s} {protocol:14s} n={regime:>4s} {clf:3s} fold {k}: "
                                  f"OA={row['OA']:.3f} kappa={row['kappa']:.3f} ({elapsed:.1f}s) {params or ''}",
                                  flush=True)
    if diag_rows:
        diag = pd.DataFrame(diag_rows)
        if (RESULTS / "folds.csv").exists():
            diag = pd.concat([pd.read_csv(RESULTS / "folds.csv"), diag])
        diag.drop_duplicates(["dataset", "protocol", "fold"], keep="last").to_csv(RESULTS / "folds.csv", index=False)


def summarise() -> pd.DataFrame:
    """Mean ± std over folds → summary.csv; pooled confusion matrices → confusion_matrices.npz.

    Reads the classical results and, when present, the deep-model files written by run_deep.py.
    """
    files = [RESULTS / "metrics_folds.csv", *sorted(RESULTS.glob("metrics_deep_*.csv"))]
    df = pd.concat([pd.read_csv(f, dtype={"regime": str}) for f in files if f.exists()], ignore_index=True)
    group = ["dataset", "features", "protocol", "regime", "classifier"]
    metrics = ["OA", "AA", "kappa", "macro_F1"]
    f1_cols = [c for c in df.columns if c.startswith("F1_")]
    agg = df.groupby(group, sort=False).agg(
        **{f"{m}_mean": (m, "mean") for m in metrics}, **{f"{m}_std": (m, "std") for m in metrics},
        **{c: (c, "mean") for c in f1_cols},
        n_folds=("fold", "count"), n_train_mean=("n_train", "mean"), seconds_total=("seconds", "sum"))
    agg = agg.reset_index()
    agg.to_csv(RESULTS / "summary.csv", index=False, float_format="%.4f")
    matrices = {}
    for keys, sub in df.groupby(group, sort=False):
        matrices["|".join(map(str, keys))] = np.sum([np.array(json.loads(c)) for c in sub["confusion"]], axis=0)
    np.savez_compressed(RESULTS / "confusion_matrices.npz", **matrices)
    return agg


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--datasets", nargs="+", default=list(CONFIGS), choices=list(CONFIGS))
    ap.add_argument("--features", nargs="+", default=None, choices=["spectre", "spectre+BD"])
    ap.add_argument("--protocols", nargs="+", default=list(PROTOCOLS), choices=PROTOCOLS)
    ap.add_argument("--regimes", nargs="+", default=list(REGIMES), choices=list(REGIMES))
    ap.add_argument("--classifiers", nargs="+", default=list(CLASSIFIERS), choices=CLASSIFIERS)
    ap.add_argument("--summarise", action="store_true", help="only rebuild summary.csv and the confusion matrices")
    args = ap.parse_args()
    if not args.summarise:
        run(args.datasets, args.features, args.protocols, args.regimes, args.classifiers)
    summarise()
    print(f"\nwritten: {RESULTS / 'summary.csv'}")


if __name__ == "__main__":
    main()
