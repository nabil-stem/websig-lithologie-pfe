"""C4 (optional part) — compact deep spectral models on the same folds as the classical models.

Two pixel-wise (spectrum-only) models, CPU, small on purpose:

* ``cnn1d`` — reference 1-D CNN (3 conv blocks + MLP head, ~90 k parameters).
* ``specformer`` — SpectralFormer-style transformer (Hong et al., IEEE TGRS 2022): the spectrum is
  cut into groups of ``GROUP`` adjacent bands, each group is a token (group-wise spectral
  embedding), plus a CLS token and learned positional embeddings, then 2 pre-norm transformer
  layers (d = 64, 4 heads, ~70 k parameters). Not implemented: the cross-layer adaptive fusion skips and the
  patch-wise (spatial) variant — spatial patches would make random-CV leakage even larger. The
  supervisor's "MHSU-Former" could not be found; this is the closest well-documented design.

No leakage: per-band standardisation uses training-fold statistics only; there is no early
stopping on test pixels — every model trains for a fixed ``STEPS`` mini-batch iterations (AdamW,
cosine schedule), whatever the training-set size. Seeds are fixed (results are reproducible on the
same machine; CPU thread scheduling can change the last digit).

Results go to ``results/metrics_deep_<model>.csv`` (same columns as the classical models; one file
per model so that the two models can run in parallel), then ``summary.csv`` is rebuilt with
everything. Run from ``lab/`` (needs ``uv sync --extra dl``; on a shared 16-thread CPU about
40 s per CNN fit and 50–90 s per transformer fit, i.e. ~30 min per model for the 45 fits)::

    .venv/Scripts/python.exe classification/run_deep.py --models cnn1d
    .venv/Scripts/python.exe classification/run_deep.py --models specformer
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import confusion_matrix
from torch import nn

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from run_classifiers import (  # noqa: E402
    CONFIGS, KEY, REGIMES, RESULTS, SEED, cap_per_class, load, make_folds, scores, summarise, test_subset,
)

STEPS = 1000          # fixed number of mini-batch iterations per model and fold
BATCH = 128
LR = 1e-3
GROUP = 10            # adjacent bands per transformer token
# CPU budget: the honest spatial protocol at 100 and 1000 px/class, and the random protocol at
# 1000 px/class only, to measure its inflation too (3 datasets × 3 settings × 5 folds = 45 fits).
DEEP_PLAN = [("spatial", ["100", "1000"]), ("random", ["1000"])]


class CNN1D(nn.Module):
    def __init__(self, n_bands: int, n_classes: int):
        super().__init__()
        def block(i, o, k):
            return nn.Sequential(nn.Conv1d(i, o, k, padding=k // 2), nn.BatchNorm1d(o), nn.ReLU())
        self.features = nn.Sequential(block(1, 32, 7), nn.MaxPool1d(2), block(32, 64, 5), nn.MaxPool1d(2),
                                      block(64, 64, 3), nn.AdaptiveAvgPool1d(8))
        self.head = nn.Sequential(nn.Flatten(), nn.Linear(64 * 8, 128), nn.ReLU(), nn.Dropout(0.3),
                                  nn.Linear(128, n_classes))

    def forward(self, x):
        return self.head(self.features(x.unsqueeze(1)))


class SpecFormer(nn.Module):
    def __init__(self, n_bands: int, n_classes: int, d: int = 64, layers: int = 2, heads: int = 4):
        super().__init__()
        self.n_tokens = -(-n_bands // GROUP)
        self.pad = self.n_tokens * GROUP - n_bands
        self.embed = nn.Linear(GROUP, d)
        self.cls = nn.Parameter(torch.zeros(1, 1, d))
        self.pos = nn.Parameter(torch.randn(1, self.n_tokens + 1, d) * 0.02)
        layer = nn.TransformerEncoderLayer(d, heads, dim_feedforward=2 * d, dropout=0.1,
                                           batch_first=True, norm_first=True)
        self.encoder = nn.TransformerEncoder(layer, layers, enable_nested_tensor=False)
        self.norm = nn.LayerNorm(d)
        self.head = nn.Linear(d, n_classes)

    def forward(self, x):
        x = nn.functional.pad(x, (0, self.pad))
        tokens = self.embed(x.view(x.shape[0], self.n_tokens, GROUP))
        tokens = torch.cat([self.cls.expand(x.shape[0], -1, -1), tokens], dim=1) + self.pos
        return self.head(self.norm(self.encoder(tokens)[:, 0]))


MODELS = {"cnn1d": CNN1D, "specformer": SpecFormer}


def fit_predict(model_name: str, x_tr, y_tr, x_te, seed: int) -> np.ndarray:
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    mean, std = x_tr.mean(axis=0), x_tr.std(axis=0) + 1e-6        # training statistics only
    classes = np.unique(y_tr)
    target = torch.as_tensor(np.searchsorted(classes, y_tr))
    xt = torch.as_tensor((x_tr - mean) / std, dtype=torch.float32)
    model = MODELS[model_name](x_tr.shape[1], len(classes))
    opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, STEPS)
    loss_fn = nn.CrossEntropyLoss()
    model.train()
    for _ in range(STEPS):
        idx = torch.as_tensor(rng.integers(0, len(xt), min(BATCH, len(xt))))
        loss = loss_fn(model(xt[idx]), target[idx])
        opt.zero_grad()
        loss.backward()
        opt.step()
        sched.step()
    model.eval()
    with torch.no_grad():
        xe = torch.as_tensor((x_te - mean) / std, dtype=torch.float32)
        logits = torch.cat([model(xe[i:i + 2048]) for i in range(0, len(xe), 2048)])
    return classes[logits.argmax(1).numpy()]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--datasets", nargs="+", default=list(CONFIGS), choices=list(CONFIGS))
    ap.add_argument("--models", nargs="+", default=list(MODELS), choices=list(MODELS))
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()
    torch.set_num_threads(args.threads)

    for model_name in args.models:
        run_model(model_name, args.datasets)
    summarise()


def run_model(model_name: str, datasets_: list[str]) -> None:
    out_csv = RESULTS / f"metrics_deep_{model_name}.csv"
    done = set(map(tuple, pd.read_csv(out_csv, usecols=KEY, dtype=str).values.tolist())) if out_csv.exists() else set()
    for name in datasets_:
        pixels, features, classes = load(name)
        x = features["spectre"]
        for protocol, regimes in DEEP_PLAN:
            folds = make_folds(name, pixels, protocol)
            for regime in regimes:
                for k, fold in enumerate(folds):
                    key = (name, "spectre", protocol, regime, model_name, str(k))
                    if key in done:
                        continue
                    train = cap_per_class(fold.train, pixels.y, REGIMES[regime], SEED + k)
                    test = test_subset(fold.test, k)
                    t0 = time.perf_counter()
                    pred = fit_predict(model_name, x[train], pixels.y[train], x[test], SEED + k)
                    elapsed = time.perf_counter() - t0
                    row = dict(zip(KEY, key)) | scores(pixels.y[test], pred, classes) | {
                        "n_train": len(train), "n_test": len(test), "seconds": round(elapsed, 2),
                        "params": json.dumps({"steps": STEPS, "batch": BATCH}),
                        "confusion": json.dumps(confusion_matrix(pixels.y[test], pred, labels=classes).tolist()),
                    }
                    pd.DataFrame([row]).to_csv(out_csv, mode="a", header=not out_csv.exists(), index=False)
                    print(f"{name:16s} {protocol:8s} n={regime:>4s} {model_name:10s} fold {k}: "
                          f"OA={row['OA']:.3f} kappa={row['kappa']:.3f} ({elapsed:.1f}s)", flush=True)


if __name__ == "__main__":
    main()
