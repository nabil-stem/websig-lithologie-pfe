"""Supervised classification of the cube window by an SVM trained on the geologist's seeds.

The C4 study (lab/classification) compared Random Forest, SVM, XGBoost, a 1-D CNN and a spectral
transformer under spatial cross-validation: the RBF SVM was best on every dataset and sample size.

* Training examples: each seed pixel plus the pixels of its (2r+1)² neighbourhood that are valid
  and within ``max_angle_deg`` of it (same material, a few metres away) — 5 seeds become a few
  dozen examples, all tagged with their seed so they always stay together.
* Hyper-parameters (C, γ) by cross-validation grouped by seed, inside the training data only.
* Accuracy estimate: cross-validation grouped by seed (a seed's examples are never split between
  training and test — random splits leak neighbouring pixels and overstate accuracy by 2–11 points,
  see lab/classification/RESULTS.md). Reported as overall accuracy, kappa and F1 per class.
* Map: every allowed pixel gets the most probable class; below ``min_probability`` it stays
  unclassified (0), like the Random Walker.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

SeedsByClass = dict[str, list[tuple[int, int]]]
C_GRID = (1.0, 10.0, 100.0, 1000.0, 10_000.0, 100_000.0)
GAMMA_SCALE = (0.1, 0.3, 1.0, 3.0, 10.0)   # × the "scale" default 1 / n_features


@dataclass
class SvmReport:
    classes: list[str]
    examples: dict[str, int]
    seeds: dict[str, int]
    c: float
    gamma: float
    cv_folds: int
    cv: dict | None = None             # {"oa", "kappa", "f1": {class: f1}} or None if too few seeds
    notes: list[str] = field(default_factory=list)


def training_examples(cube: np.ndarray, seeds: SeedsByClass, *, allowed: np.ndarray | None = None,
                      band_mask: np.ndarray | None = None, radius: int = 1,
                      max_angle_deg: float = 3.0) -> tuple[np.ndarray, np.ndarray, np.ndarray,
                                                          list[str]]:
    """X (n, bands), y (n,) class index, groups (n,) seed index, class names (sorted)."""
    data = cube if band_mask is None else cube[np.asarray(band_mask, bool)]
    names = sorted(seeds)
    rows, cols = data.shape[1:]
    valid = np.isfinite(data).all(axis=0)
    if allowed is not None:
        valid &= allowed
    xs, ys, groups = [], [], []
    group = 0
    cos_min = np.cos(np.radians(max_angle_deg))
    for k, name in enumerate(names):
        for r, c in seeds[name]:
            if not valid[r, c]:
                continue
            ref = data[:, r, c]
            r0, r1 = max(0, r - radius), min(rows, r + radius + 1)
            c0, c1 = max(0, c - radius), min(cols, c + radius + 1)
            patch = data[:, r0:r1, c0:c1].reshape(data.shape[0], -1)
            ok = valid[r0:r1, c0:c1].ravel()
            norms = np.linalg.norm(patch, axis=0) * np.linalg.norm(ref)
            cos = np.where(norms > 0, ref @ patch / np.maximum(norms, 1e-12), -1.0)
            keep = ok & (cos >= cos_min)
            xs.append(patch[:, keep].T)
            ys.append(np.full(int(keep.sum()), k))
            groups.append(np.full(int(keep.sum()), group))
            group += 1
    if not xs:
        raise ValueError("Aucune graine valide pour l'apprentissage")
    return np.vstack(xs), np.concatenate(ys), np.concatenate(groups), names


def _model(c: float, gamma: float, probability: bool, seed: int):
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.svm import SVC

    svm = make_pipeline(StandardScaler(), SVC(C=c, gamma=gamma, kernel="rbf",
                                              class_weight="balanced"))
    if not probability:
        return svm
    # Platt scaling, as SVC(probability=True) did (that parameter is deprecated in scikit-learn
    # 1.9 and removed in 1.11): one SVM on all examples, calibrated on cross-validated scores.
    from sklearn.calibration import CalibratedClassifierCV

    return CalibratedClassifierCV(svm, method="sigmoid", ensemble=False, cv=3)


def _grouped_folds(y: np.ndarray, groups: np.ndarray, folds: int):
    from sklearn.model_selection import StratifiedGroupKFold

    return list(StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=0)
                .split(np.zeros(len(y)), y, groups))


def fit_svm(x: np.ndarray, y: np.ndarray, groups: np.ndarray, *, seed: int = 0,
            probability: bool = True, inner_folds: int = 3):
    """Standardised RBF SVM; (C, γ) chosen by CV grouped by seed when every class has ≥ 2 groups.

    Returns (fitted pipeline, C, γ). Usable on any (pixels, features) training set — the lab
    validates this very function on the public benchmarks.
    """
    from sklearn.metrics import cohen_kappa_score

    # sklearn's gamma="scale" is 1 / (n_features · var(X)); X is standardised first, so var = 1.
    base_gamma = 1.0 / x.shape[1]
    per_class_groups = min(len(np.unique(groups[y == k])) for k in np.unique(y))
    best = (10.0, base_gamma)
    if len(np.unique(y)) >= 2 and per_class_groups >= 2:
        folds = _grouped_folds(y, groups, min(inner_folds, per_class_groups))
        best_score = -np.inf
        for c in C_GRID:
            for scale in GAMMA_SCALE:
                gamma = base_gamma * scale
                scores = []
                for train, test in folds:
                    model = _model(c, gamma, False, seed).fit(x[train], y[train])
                    scores.append(cohen_kappa_score(y[test], model.predict(x[test])))
                score = float(np.mean(scores))
                if score > best_score + 1e-9:
                    best_score, best = score, (c, gamma)
    model = _model(best[0], best[1], probability, seed).fit(x, y)
    return model, best[0], best[1]


def cross_validate(x: np.ndarray, y: np.ndarray, groups: np.ndarray, names: list[str], *,
                   folds: int = 5, seed: int = 0) -> dict | None:
    """Accuracy estimated by CV grouped by seed (tuning nested inside each training fold)."""
    from sklearn.metrics import accuracy_score, cohen_kappa_score, f1_score

    per_class_groups = min(len(np.unique(groups[y == k])) for k in np.unique(y))
    if len(np.unique(y)) < 2 or per_class_groups < 2:
        return None
    k = min(folds, per_class_groups)
    truth, predicted = [], []
    for train, test in _grouped_folds(y, groups, k):
        model, _, _ = fit_svm(x[train], y[train], groups[train], seed=seed, probability=False)
        truth.append(y[test])
        predicted.append(model.predict(x[test]))
    t, p = np.concatenate(truth), np.concatenate(predicted)
    f1 = f1_score(t, p, labels=list(range(len(names))), average=None, zero_division=0)
    return {"folds": k, "oa": round(float(accuracy_score(t, p)), 4),
            "kappa": round(float(cohen_kappa_score(t, p)), 4),
            "f1": {name: round(float(v), 4) for name, v in zip(names, f1, strict=True)}}


def svm_classify(cube: np.ndarray, seeds: SeedsByClass, *, allowed: np.ndarray | None = None,
                 band_mask: np.ndarray | None = None, radius: int = 1,
                 max_angle_deg: float = 3.0, min_probability: float = 0.0, seed: int = 0,
                 chunk: int = 50_000) -> tuple[np.ndarray, np.ndarray, list[str], SvmReport]:
    """Labels (rows, cols; 0 = unclassified, k = names[k-1]), max probability, names, report."""
    x, y, groups, names = training_examples(cube, seeds, allowed=allowed, band_mask=band_mask,
                                             radius=radius, max_angle_deg=max_angle_deg)
    if len(np.unique(y)) < 2:
        raise ValueError("SVM : au moins deux classes de graines exploitables")
    notes: list[str] = []
    cv = cross_validate(x, y, groups, names, seed=seed)
    if cv is None:
        notes.append("Exactitude non estimée : il faut au moins 2 graines par classe.")
    model, c, gamma = fit_svm(x, y, groups, seed=seed, probability=True)

    data = cube if band_mask is None else cube[np.asarray(band_mask, bool)]
    rows, cols = data.shape[1:]
    flat = data.reshape(data.shape[0], -1)
    ok = np.isfinite(flat).all(axis=0)
    if allowed is not None:
        ok &= allowed.ravel()
    labels = np.zeros(rows * cols, dtype=np.int32)
    probability = np.zeros(rows * cols, dtype=np.float32)
    index = np.flatnonzero(ok)
    for start in range(0, index.size, chunk):
        part = index[start:start + chunk]
        prob = model.predict_proba(flat[:, part].T)
        best = prob.argmax(axis=1)
        labels[part] = model.classes_[best] + 1
        probability[part] = prob[np.arange(part.size), best]
    labels[probability < min_probability] = 0
    report = SvmReport(
        classes=names,
        examples={n: int((y == k).sum()) for k, n in enumerate(names)},
        seeds={n: int(len(np.unique(groups[y == k]))) for k, n in enumerate(names)},
        c=float(c), gamma=float(gamma), cv_folds=cv["folds"] if cv else 0, cv=cv, notes=notes)
    return labels.reshape(rows, cols), probability.reshape(rows, cols), names, report
