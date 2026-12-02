"""Check the application's SVM (geocore.m4_segmentation.svm.fit_svm) against the C4 lab SVM.

Same datasets, same spatial block folds, same capped training draws and test pixels as
run_classifiers.py; only the model fitting changes. The app's SVM must reach the same kappa
(within fold noise) before it is offered to geologists. Writes results/app_svm_check.csv.
Usage (from lab/): PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe classification/validate_app_svm.py
"""

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import cohen_kappa_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from classification.run_classifiers import (  # noqa: E402
    CONFIGS, REGIMES, RESULTS, SEED, load, make_folds, test_subset)
from classification.spatial_cv import block_ids, cap_per_class  # noqa: E402

from geocore.m4_segmentation.svm import fit_svm  # noqa: E402

rows = []
for name in ("indian_pines", "pavia_university", "salinas"):
    pixels, features, _ = load(name)
    x = features["spectre"]
    groups = block_ids(pixels.rows, pixels.cols, pixels.shape, CONFIGS[name].block_size)
    folds = make_folds(name, pixels, "spatial")
    for regime in ("30", "100"):
        for k, fold in enumerate(folds):
            train = cap_per_class(fold.train, pixels.y, REGIMES[regime], SEED + k)
            test = test_subset(fold.test, k)
            t0 = time.perf_counter()
            model, c, gamma = fit_svm(x[train], pixels.y[train], groups[train], seed=SEED + k,
                                      probability=False)
            kappa = cohen_kappa_score(pixels.y[test], model.predict(x[test]))
            rows.append({"dataset": name, "regime": regime, "fold": k, "kappa_app": kappa,
                         "C": c, "gamma_x_nfeat": gamma * x.shape[1],
                         "seconds": time.perf_counter() - t0})
            print(rows[-1], flush=True)

app = pd.DataFrame(rows)
lab = pd.read_csv(RESULTS / "metrics_folds.csv", dtype={"regime": str})
lab = lab[(lab.features == "spectre") & (lab.protocol == "spatial") & (lab.classifier == "svm")
          & lab.regime.isin(["30", "100"])][["dataset", "regime", "fold", "kappa"]]
lab["fold"] = lab["fold"].astype(int)
merged = app.merge(lab.rename(columns={"kappa": "kappa_lab"}), on=["dataset", "regime", "fold"])
merged.to_csv(RESULTS / "app_svm_check.csv", index=False)
summary = merged.groupby(["dataset", "regime"])[["kappa_lab", "kappa_app", "seconds"]].mean()
summary["difference"] = summary["kappa_app"] - summary["kappa_lab"]
print(summary.round(3).to_string())
