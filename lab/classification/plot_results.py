"""Figures and Markdown tables of the C4 study, from results/summary.csv and confusion_matrices.npz.

Run from ``lab/`` after ``run_classifiers.py``::

    .venv/Scripts/python.exe classification/plot_results.py

Writes in ``results/``: ``fig_folds_indian_pines.png`` (what a random vs spatial split looks like),
``fig_inflation.png`` (OA per protocol), ``fig_few_samples.png`` (kappa vs training pixels per
class), ``fig_confusion_*.png`` and ``tables.md`` (the tables pasted into RESULTS.md).
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import ListedColormap  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from common import datasets  # noqa: E402
from run_classifiers import CONFIGS, N_FOLDS, RESULTS, SEED, make_folds  # noqa: E402
from spatial_cv import block_ids, labelled_pixels  # noqa: E402

# Reference categorical palette (dataviz skill, light mode), fixed order.
BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GREEN, VIOLET, RED = (
    "#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
TEXT, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
PROTO_COLOR = {"random": ORANGE, "spatial": BLUE, "spatial_buffer": VIOLET}
PROTO_LABEL = {"random": "CV aléatoire", "spatial": "CV spatiale (blocs)", "spatial_buffer": "CV spatiale + tampon"}
CLF_COLOR = {"rf": BLUE, "svm": ORANGE, "xgb": AQUA}
CLF_LABEL = {"rf": "Random Forest", "svm": "SVM (RBF)", "xgb": "XGBoost"}
DEEP_LABEL = {"cnn1d": "CNN 1-D", "specformer": "Transformer spectral"}
DS_LABEL = {"indian_pines": "Indian Pines (AVIRIS)", "salinas": "Salinas (AVIRIS)",
            "pavia_university": "Pavia Univ. (ROSIS)"}
REGIME_ORDER = ["10", "30", "100", "1000", "tous"]

plt.rcParams.update({
    "font.size": 9, "axes.edgecolor": MUTED, "axes.labelcolor": TEXT, "xtick.color": MUTED,
    "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 130,
    "axes.titlesize": 10, "axes.titlecolor": TEXT, "legend.frameon": False,
})


def _grid(ax):
    ax.yaxis.grid(True, color=GRID, lw=0.8)
    ax.set_axisbelow(True)


def fig_folds() -> None:
    """Indian Pines: labels, random folds and spatial block folds side by side."""
    name = "indian_pines"
    scene = datasets.indian_pines()
    pixels = labelled_pixels(scene.labels, CONFIGS[name].classes)
    fold_cmap = ListedColormap([BLUE, ORANGE, AQUA, YELLOW, MAGENTA])
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.6))
    lab = np.full(scene.labels.shape, np.nan)
    lab[pixels.rows, pixels.cols] = pixels.y
    axes[0].imshow(lab, cmap="tab20", interpolation="nearest")
    axes[0].set_title("Vérité terrain (9 classes)")
    for ax, proto in zip(axes[1:], ("random", "spatial")):
        img = np.full(scene.labels.shape, np.nan)
        for k, fold in enumerate(make_folds(name, pixels, proto)):
            img[pixels.rows[fold.test], pixels.cols[fold.test]] = k
        ax.imshow(img, cmap=fold_cmap, vmin=-0.5, vmax=N_FOLDS - 0.5, interpolation="nearest")
        ax.set_title(f"{PROTO_LABEL[proto]} : couleur = pli de test")
    bs = CONFIGS[name].block_size
    for v in range(bs, scene.labels.shape[1], bs):
        axes[2].axvline(v - 0.5, color=GRID, lw=0.4)
    for h in range(bs, scene.labels.shape[0], bs):
        axes[2].axhline(h - 0.5, color=GRID, lw=0.4)
    for ax in axes:
        ax.set_xticks([]), ax.set_yticks([])
        for s in ax.spines.values():
            s.set_visible(False)
    fig.suptitle("Aléatoire : chaque pixel test a ses voisins dans l'apprentissage. "
                 f"Spatiale : des blocs entiers de {bs}×{bs} px sont mis de côté.", color=TEXT, fontsize=9)
    fig.tight_layout()
    fig.savefig(RESULTS / "fig_folds_indian_pines.png")
    plt.close(fig)


def fig_inflation(s: pd.DataFrame) -> None:
    """OA (mean ± std over folds) for each protocol, classifier and dataset, regime ≤ 1000 px/class."""
    sub = s[(s.features == "spectre") & (s.regime == "1000")]
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.7), sharey=True)
    width = 0.26
    for ax, ds in zip(axes, CONFIGS):
        d = sub[sub.dataset == ds]
        for j, proto in enumerate(PROTO_COLOR):
            rows = [d[(d.classifier == c) & (d.protocol == proto)] for c in CLF_LABEL]
            vals = [r.OA_mean.iloc[0] if len(r) else np.nan for r in rows]
            errs = [r.OA_std.iloc[0] if len(r) else 0 for r in rows]
            x = np.arange(3) + (j - 1) * width
            ax.bar(x, vals, width * 0.92, yerr=errs, color=PROTO_COLOR[proto], label=PROTO_LABEL[proto],
                   error_kw={"ecolor": MUTED, "lw": 0.8, "capsize": 2})
        ax.set_xticks(range(3), [CLF_LABEL[c] for c in CLF_LABEL])
        ax.set_title(DS_LABEL[ds])
        ax.set_ylim(0.5, 1.0)
        _grid(ax)
    axes[0].set_ylabel("Précision globale (OA)")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, fontsize=8)
    fig.suptitle("Même modèle, mêmes pixels : la CV aléatoire surestime la précision (≤ 1000 px/classe, spectre)",
                 color=TEXT, fontsize=9)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(RESULTS / "fig_inflation.png")
    plt.close(fig)


def fig_few_samples(s: pd.DataFrame) -> None:
    """Kappa vs training pixels per class; solid = spatial CV, dashed = random CV."""
    sub = s[(s.features == "spectre") & s.regime.isin(["10", "30", "100", "1000"])]
    xs = [10, 30, 100, 1000]
    fig, axes = plt.subplots(1, 3, figsize=(10, 4.0), sharey=True)
    for ax, ds in zip(axes, CONFIGS):
        for clf in CLF_LABEL:
            for proto, ls in (("random", "--"), ("spatial", "-")):
                d = sub[(sub.dataset == ds) & (sub.classifier == clf) & (sub.protocol == proto)]
                d = d.set_index("regime").reindex(["10", "30", "100", "1000"])
                ax.plot(xs, d.kappa_mean, ls, color=CLF_COLOR[clf], lw=2, marker="o", ms=4,
                        label=f"{CLF_LABEL[clf]}, {'aléatoire' if proto == 'random' else 'spatiale'}")
        ax.set_xscale("log")
        ax.set_xticks(xs, [str(x) for x in xs])
        ax.set_xlabel("pixels d'apprentissage par classe (max)")
        ax.set_title(DS_LABEL[ds])
        _grid(ax)
    axes[0].set_ylabel("kappa de Cohen")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, fontsize=8)
    fig.suptitle("Effet du nombre d'échantillons (trait plein : CV spatiale, pointillé : CV aléatoire)",
                 color=TEXT, fontsize=9)
    fig.tight_layout(rect=(0, 0.13, 1, 1))
    fig.savefig(RESULTS / "fig_few_samples.png")
    plt.close(fig)


def fig_confusion(ds: str, clf: str, regime: str = "1000") -> None:
    """Row-normalised pooled confusion matrices, random vs spatial CV."""
    mats = np.load(RESULTS / "confusion_matrices.npz")
    cfg = CONFIGS[ds]
    classes = cfg.classes or list(range(1, len(cfg.class_names) + 1))
    names = [cfg.class_names[c - 1] for c in classes]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.6))
    for ax, proto in zip(axes, ("random", "spatial")):
        key = f"{ds}|spectre|{proto}|{regime}|{clf}"
        if key not in mats:
            continue
        cm = mats[key].astype(float)
        cm /= np.maximum(cm.sum(axis=1, keepdims=True), 1)
        ax.imshow(cm, cmap="Blues", vmin=0, vmax=1)
        for i in range(len(classes)):
            for j in range(len(classes)):
                if cm[i, j] >= 0.05:
                    ax.text(j, i, f"{cm[i, j]:.2f}"[1:] if cm[i, j] < 0.995 else "1", ha="center", va="center",
                            fontsize=6, color="white" if cm[i, j] > 0.5 else TEXT)
        ax.set_xticks(range(len(classes)), names, rotation=60, ha="right", fontsize=7)
        ax.set_yticks(range(len(classes)), names, fontsize=7)
        ax.set_xlabel("classe prédite")
        ax.set_title(PROTO_LABEL[proto])
    axes[0].set_ylabel("classe vraie (lignes normalisées)")
    fig.suptitle(f"{DS_LABEL[ds]} — {CLF_LABEL[clf]}, ≤ {regime} px/classe", color=TEXT, fontsize=9)
    fig.tight_layout()
    fig.savefig(RESULTS / f"fig_confusion_{ds}_{clf}.png")
    plt.close(fig)


def _pm(m, sd) -> str:
    return f"{m:.3f} ± {sd:.3f}"


def tables(s: pd.DataFrame) -> str:
    """Markdown tables for RESULTS.md."""
    out = []
    spec = s[s.features == "spectre"]

    out.append("### Tableau 1 — CV aléatoire vs spatiale (≤ 1000 px/classe, spectre seul)\n")
    out.append("| Jeu | Classifieur | OA aléatoire | OA spatiale | OA spatiale + tampon | κ aléatoire | κ spatiale "
               "| F1-macro aléatoire | F1-macro spatiale | Écart OA (pts) |")
    out.append("|---|---|---|---|---|---|---|---|---|---|")
    for ds in CONFIGS:
        for clf in CLF_LABEL:
            g = spec[(spec.dataset == ds) & (spec.classifier == clf) & (spec.regime == "1000")].set_index("protocol")
            if not {"random", "spatial"} <= set(g.index):
                continue
            r, sp = g.loc["random"], g.loc["spatial"]
            buf = _pm(g.loc["spatial_buffer"].OA_mean, g.loc["spatial_buffer"].OA_std) if "spatial_buffer" in g.index else "—"
            out.append(f"| {DS_LABEL[ds]} | {CLF_LABEL[clf]} | {_pm(r.OA_mean, r.OA_std)} | {_pm(sp.OA_mean, sp.OA_std)} "
                       f"| {buf} | {r.kappa_mean:.3f} | {sp.kappa_mean:.3f} | {r.macro_F1_mean:.3f} "
                       f"| {sp.macro_F1_mean:.3f} | {100 * (r.OA_mean - sp.OA_mean):+.1f} |")

    out.append("\n### Tableau 2 — Peu d'échantillons : kappa moyen (CV aléatoire → CV spatiale)\n")
    out.append("| Jeu | Classifieur | 10 px/cl. | 30 px/cl. | 100 px/cl. | 1000 px/cl. | tous les px |")
    out.append("|---|---|---|---|---|---|---|")
    for ds in CONFIGS:
        for clf in CLF_LABEL:
            g = spec[(spec.dataset == ds) & (spec.classifier == clf)]
            cells = []
            for reg in REGIME_ORDER:
                r = g[(g.regime == reg) & (g.protocol == "random")]
                sp = g[(g.regime == reg) & (g.protocol == "spatial")]
                cells.append(f"{r.kappa_mean.iloc[0]:.2f} → **{sp.kappa_mean.iloc[0]:.2f}**"
                             if len(r) and len(sp) else "—")
            out.append(f"| {DS_LABEL[ds]} | {CLF_LABEL[clf]} | " + " | ".join(cells) + " |")

    bd = s[s.features == "spectre+BD"]
    if len(bd):
        out.append("\n### Tableau 3 — Ajout des 5 profondeurs de bande (CV spatiale) : "
                   "Δκ = κ(spectre + BD) − κ(spectre)\n")
        out.append("| Jeu | Classifieur | 10 px/cl. | 30 px/cl. | 100 px/cl. | 1000 px/cl. |")
        out.append("|---|---|---|---|---|---|")
        for ds in ("indian_pines", "salinas"):
            for clf in CLF_LABEL:
                cells = []
                for reg in ["10", "30", "100", "1000"]:
                    a = spec[(spec.dataset == ds) & (spec.classifier == clf) & (spec.regime == reg) & (spec.protocol == "spatial")]
                    b = bd[(bd.dataset == ds) & (bd.classifier == clf) & (bd.regime == reg) & (bd.protocol == "spatial")]
                    cells.append(f"{b.kappa_mean.iloc[0] - a.kappa_mean.iloc[0]:+.3f}" if len(a) and len(b) else "—")
                out.append(f"| {DS_LABEL[ds]} | {CLF_LABEL[clf]} | " + " | ".join(cells) + " |")

    if spec.classifier.isin(list(DEEP_LABEL)).any():
        out.append("\n### Tableau 4 — Modèles profonds vs classiques (spectre seul, kappa moyen ± écart-type)\n")
        out.append("| Jeu | Modèle | spatiale 100 px/cl. | spatiale 1000 px/cl. | aléatoire 1000 px/cl. |")
        out.append("|---|---|---|---|---|")
        for ds in CONFIGS:
            for clf, label in (CLF_LABEL | DEEP_LABEL).items():
                cells = []
                for proto, reg in (("spatial", "100"), ("spatial", "1000"), ("random", "1000")):
                    r = spec[(spec.dataset == ds) & (spec.classifier == clf) & (spec.protocol == proto) & (spec.regime == reg)]
                    cells.append(_pm(r.kappa_mean.iloc[0], r.kappa_std.iloc[0]) if len(r) else "—")
                out.append(f"| {DS_LABEL[ds]} | {label} | " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


def main() -> None:
    s = pd.read_csv(RESULTS / "summary.csv", dtype={"regime": str})
    fig_folds()
    fig_inflation(s)
    fig_few_samples(s)
    for ds, clf in (("indian_pines", "svm"), ("pavia_university", "rf")):
        fig_confusion(ds, clf)
    (RESULTS / "tables.md").write_text(tables(s), encoding="utf-8")
    print("figures and tables written to", RESULTS)


if __name__ == "__main__":
    main()
