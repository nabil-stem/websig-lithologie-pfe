"""C2 fusion benchmark: every method x every public reference dataset, Wald protocol.

Each (dataset, method) runs in its own subprocess so that a slow method can be stopped after
``--timeout`` seconds (recorded as "timeout") and so that peak memory is measured per method.
Results are merged into ``results/fusion_results.csv`` (one row per protocol x dataset x method,
all metrics as columns); figures and Markdown tables are rebuilt from that CSV.

Run from lab/ (Windows, uv environment):
    .venv/Scripts/python.exe fusion/run_benchmark.py                       # main protocol
    .venv/Scripts/python.exe fusion/run_benchmark.py --blur box            # sensitivity: box PSF
    .venv/Scripts/python.exe fusion/run_benchmark.py --snr 30              # sensitivity: noise
    .venv/Scripts/python.exe fusion/run_benchmark.py --figures-only        # redraw from the CSV
Options: --datasets cuprite salinas  --methods hybrid sfim  --timeout 600  --resume
Real EMIT (opt-in): --datasets khouribga_wald --blur box   /   --datasets khouribga_qnr
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

LAB = Path(__file__).resolve().parents[1]
if str(LAB) not in sys.path:
    sys.path.insert(0, str(LAB))

from common import datasets  # noqa: E402
from fusion import metrics, protocol  # noqa: E402
from fusion.methods import LABELS, METHODS  # noqa: E402

RESULTS = Path(__file__).resolve().parent / "results"
CSV = RESULTS / "fusion_results.csv"
def cuprite_scene() -> datasets.Scene:
    """Cuprite with the pixel order fixed (the shared loader is NOT modified here).

    ``common.datasets.cuprite()`` rebuilds the image column-major from ``Y`` (bands, pixels); the
    columns come out scrambled: lag-1 column autocorrelation 0.10 (lag-6: 0.29) against 0.96
    along rows. Row-major order, ``Y.T.reshape(H, W, B)``, gives 0.96 on both axes, as for every
    other AVIRIS scene. Wavelengths are kept from the shared loader.
    """
    import scipy.io as sio

    scene, _library = datasets.cuprite()
    raw = sio.loadmat(datasets.DATA / "Cuprite.mat")
    rows, cols = int(raw["H"].item()), int(raw["W"].item())
    scene.cube = raw["Y"].T.reshape(rows, cols, -1).astype(np.float64)
    return scene


DATASETS = {
    "indian_pines": datasets.indian_pines,
    "salinas": datasets.salinas,
    "pavia_university": datasets.pavia_university,
    "cuprite": cuprite_scene,
}
REAL = ("khouribga_wald", "khouribga_qnr")    # real EMIT + S2, see real_emit.py (opt-in)
DATASET_LABELS = {"indian_pines": "Indian Pines", "salinas": "Salinas",
                  "pavia_university": "Pavia University", "cuprite": "Cuprite",
                  "khouribga_wald": "Khouribga, EMIT réel (Wald 60 → 360 m)",
                  "khouribga_qnr": "Khouribga, EMIT réel 10 m (sans référence)"}
SWIR_FEATURES = ("cfa_2150", "aloh_2205", "sioh_2250", "co3_2330")
MAP_FEATURES = ("aloh_2205", "co3_2330")     # band-depth maps kept for the Cuprite figure


def protocol_tag(blur: str, snr: float | None) -> str:
    tag = "gauss" if blur == "gaussian" else "box"
    return tag if snr is None else f"{tag}_snr{snr:g}"


# ------------------------------------------------------------------------------------------------
# Peak memory of the current process (working set on Windows, max RSS elsewhere)

def _current_memory() -> int:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        *[(f"f{i}", ctypes.c_size_t) for i in range(6)]]

        kernel32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters),
                                               wintypes.DWORD]
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters),
                                   counters.cb)
        return int(counters.WorkingSetSize)
    import resource
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * 1024


class PeakMemory:
    """Samples the process memory every 10 ms; `.peak_mib` = peak above the starting level."""

    def __enter__(self):
        self.base = self.peak = _current_memory()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _run(self):
        while not self._stop.is_set():
            self.peak = max(self.peak, _current_memory())
            time.sleep(0.01)

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()
        self.peak = max(self.peak, _current_memory())
        self.peak_mib = (self.peak - self.base) / 2**20


# ------------------------------------------------------------------------------------------------
# Worker: one dataset x one method, in a subprocess

def load_pair(dataset: str, blur: str, snr: float | None) -> protocol.WaldPair:
    if dataset in REAL:
        from fusion import real_emit
        if snr is not None:
            raise ValueError("no simulated noise on real data")
        return (real_emit.wald_pair("box" if blur == "box" else "gaussian")
                if dataset == "khouribga_wald" else real_emit.full_resolution_pair())
    scene = DATASETS[dataset]()
    return protocol.simulate(scene.name, scene.cube, scene.wavelengths_nm, blur=blur, snr_db=snr)


def run_worker(dataset: str, method: str, blur: str, snr: float | None, out_json: Path) -> None:
    pair = load_pair(dataset, blur, snr)
    if method == "reference" and pair.reference is None:
        raise ValueError("no reference on full-resolution real data")
    with PeakMemory() as memory:
        start = time.perf_counter()
        fused = pair.reference.copy() if method == "reference" else METHODS[method](pair)
        seconds = time.perf_counter() - start
    fused = np.asarray(fused, dtype=np.float64)
    expected = (*pair.msi_hr.shape[:2], pair.hsi_lr.shape[-1])
    if fused.shape != expected:
        raise ValueError(f"{method} returned {fused.shape}, expected {expected}")
    finite = float(np.isfinite(fused).mean())
    fused = np.nan_to_num(fused, nan=0.0, posinf=0.0, neginf=0.0)
    row = {
        "seconds": seconds, "peak_mem_mib": memory.peak_mib, "finite_fraction": finite,
        "fused_min": float(fused.min()), "fused_max": float(fused.max()),
        "n_bands": int(expected[-1]), "msi_bands": " ".join(pair.msi_names),
        "shape_hr": "x".join(map(str, expected[:2])),
    }
    if pair.reference is not None:
        row.update(ref_min=float(pair.reference.min()), ref_max=float(pair.reference.max()))
        row.update(metrics.full_reference(pair.reference, fused, pair.ratio, pair.wavelengths_nm))
    msi_lr = protocol.degrade(pair.msi_hr, pair.ratio, pair.sigma)
    row.update(metrics.qnr(fused, pair.hsi_lr, pair.msi_hr, msi_lr, pair.ratio))
    if dataset == "cuprite" and blur == "gaussian" and snr is None:
        from geocore.m4_segmentation.spectral_features import FEATURES, band_depth
        maps_dir = RESULTS / "maps"
        maps_dir.mkdir(parents=True, exist_ok=True)
        maps = {k: band_depth(pair.wavelengths_nm, fused, FEATURES[k]).astype(np.float16)
                for k in MAP_FEATURES}
        np.savez_compressed(maps_dir / f"cuprite_{method}.npz", **maps)
    out_json.write_text(json.dumps(row))


# ------------------------------------------------------------------------------------------------
# Orchestrator

def _merge(rows: list[dict]) -> None:
    import pandas as pd

    new = pd.DataFrame(rows)
    if CSV.exists():
        old = pd.read_csv(CSV)
        key = ["protocol", "dataset", "method"]
        old = old[~old.set_index(key).index.isin(new.set_index(key).index)]
        new = pd.concat([old, new], ignore_index=True)
    order = {name: i for i, name in enumerate([*METHODS, "reference"])}
    new = new.sort_values(["protocol", "dataset", "method"],
                          key=lambda s: s.map(order) if s.name == "method" else s)
    RESULTS.mkdir(parents=True, exist_ok=True)
    new.to_csv(CSV, index=False, float_format="%.6g")


def _done(tag: str) -> set[tuple[str, str]]:
    if not CSV.exists():
        return set()
    import pandas as pd
    df = pd.read_csv(CSV)
    df = df[(df.protocol == tag) & (df.status == "ok")]
    return set(zip(df.dataset, df.method))


def run_all(args) -> None:
    tag = protocol_tag(args.blur, args.snr)
    done = _done(tag) if args.resume else set()
    scratch = RESULTS / ".tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    for dataset in args.datasets:
        for method in args.methods:
            if (dataset, method) in done:
                continue
            out = scratch / f"{tag}_{dataset}_{method}.json"
            out.unlink(missing_ok=True)
            cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", dataset, method,
                   "--blur", args.blur, "--out", str(out)]
            if args.snr is not None:
                cmd += ["--snr", str(args.snr)]
            row = {"protocol": tag, "dataset": dataset, "method": method}
            start = time.perf_counter()
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=args.timeout,
                                      env={**os.environ, "PYTHONIOENCODING": "utf-8"}, cwd=LAB)
                if proc.returncode == 0 and out.exists():
                    row.update(status="ok", **json.loads(out.read_text()))
                else:
                    tail = (proc.stderr or proc.stdout).strip().splitlines()[-1:]
                    row.update(status="error", error=tail[0] if tail else f"exit {proc.returncode}")
            except subprocess.TimeoutExpired:
                row.update(status="timeout", seconds=float(args.timeout))
            wall = time.perf_counter() - start
            if row["status"] != "ok":
                summary = row.get("error", "")
            elif "SAM_deg" in row:
                summary = (f"SAM {row['SAM_deg']:.3f} deg  PSNR {row['PSNR_dB']:.2f} dB  "
                           f"t {row['seconds']:.1f} s")
            else:
                summary = f"QNR {row['QNR']:.3f}  t {row['seconds']:.1f} s"
            print(f"[{tag}] {dataset:16s} {method:9s} {row['status']:7s} {summary} "
                  f"(wall {wall:.0f} s)", flush=True)
            _merge([row])
            out.unlink(missing_ok=True)


# ------------------------------------------------------------------------------------------------
# Tables and figures (from the CSV only)

def swir_bd_mean(df):
    cols = [f"BD_{k}_r" for k in SWIR_FEATURES if f"BD_{k}_r" in df]
    return df[cols].mean(axis=1, skipna=False) if cols else np.nan


def _fmt(value, spec: str) -> str:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "—"
    return "—" if not np.isfinite(value) else format(value, spec)


def markdown_tables(df) -> str:
    """One Markdown table per protocol x dataset with the headline metrics."""
    lines = []
    for tag in sorted(df.protocol.unique()):
        for dataset in [*DATASETS, *REAL]:
            sub = df[(df.protocol == tag) & (df.dataset == dataset) & (df.method != "reference")]
            if sub.empty:
                continue
            ref = df[(df.protocol == tag) & (df.dataset == dataset) & (df.method == "reference")]
            lines += [f"### {DATASET_LABELS[dataset]} — protocole `{tag}`", ""]
            if not ref.empty:
                lines += [f"QNR de la vérité terrain elle-même : {ref.QNR.iloc[0]:.3f}", ""]
            lines += ["| Méthode | SAM (°) ↓ | ERGAS ↓ | RMSE ↓ | PSNR (dB) ↑ | SSIM ↑ | Q ↑ | "
                      "CC ↑ | sCC ↑ | r Fe³⁺ 900 ↑ | r prof. SWIR ↑ | QNR ↑ | Temps (s) | "
                      "Mém. (Mio) |", "|" + "---|" * 14]
            for _, r in sub.iterrows():
                if r.status != "ok":
                    lines.append(f"| {LABELS[r.method]} | *{r.status}* |" + " |" * 12)
                    continue
                cells = [_fmt(r.get(c), s) for c, s in (
                    ("SAM_deg", ".3f"), ("ERGAS", ".3f"), ("RMSE", ".4f"), ("PSNR_dB", ".2f"),
                    ("SSIM", ".3f"), ("Q", ".3f"), ("CC", ".3f"), ("sCC", ".3f"),
                    ("BD_fe3_900_r", ".3f"), ("swir_bd", ".3f"), ("QNR", ".3f"),
                    ("seconds", ".1f"), ("peak_mem_mib", ".0f"))]
                lines.append(f"| {LABELS[r.method]} | " + " | ".join(cells) + " |")
            lines.append("")
    return "\n".join(lines)


def make_figures(df) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    main = df[(df.protocol == "gauss") & (df.status == "ok") & (df.method != "reference")]
    if main.empty:
        return
    highlight, baseline, other, ink, muted = "#257de0", "#191919", "#b8b8b8", "#191919", "#666666"
    plt.rcParams.update({"font.size": 9, "axes.edgecolor": muted, "axes.labelcolor": ink,
                         "xtick.color": muted, "ytick.color": muted,
                         "axes.spines.top": False, "axes.spines.right": False})

    def colour(method):
        return highlight if method == "hybrid" else baseline if method == "bilinear" else other

    # 1. Per-dataset horizontal bars for the headline metrics.
    panels = [("SAM_deg", "SAM (°), plus bas = mieux", True),
              ("ERGAS", "ERGAS, plus bas = mieux", True),
              ("sCC", "sCC (détail spatial), plus haut = mieux", False),
              ("swir_bd", "r prof. de bande SWIR, plus haut = mieux", False)]
    fig, axes = plt.subplots(len(panels), 4, figsize=(15, 13), constrained_layout=True)
    for j, dataset in enumerate(DATASETS):
        sub = main[main.dataset == dataset]
        for i, (col, title, lower) in enumerate(panels):
            ax = axes[i, j]
            values = sub[["method", col]].dropna()
            if values.empty:
                ax.text(0.5, 0.5, "sans objet\n(pas de SWIR)", ha="center", va="center",
                        color=muted, transform=ax.transAxes)
                ax.set_axis_off()
                ax.set_title(f"{DATASET_LABELS[dataset]}\n{title}", fontsize=9, loc="left")
                continue
            values = values.sort_values(col, ascending=not lower)
            y = np.arange(len(values))
            ax.barh(y, values[col], color=[colour(m) for m in values.method], height=0.7)
            ax.set_yticks(y, [LABELS[m] for m in values.method])
            for yy, v in zip(y, values[col]):
                ax.text(v, yy, f" {v:.3g}", va="center", fontsize=7.5, color=ink)
            lo = 0 if col in ("SAM_deg", "ERGAS") else max(0, values[col].min() - 0.1)
            ax.set_xlim(lo, values[col].max() * 1.15)
            ax.grid(axis="x", color="#e5e5e5", linewidth=0.6)
            ax.set_axisbelow(True)
            ax.set_title(f"{DATASET_LABELS[dataset]}\n{title}", fontsize=9, loc="left")
    fig.suptitle("Benchmark de fusion C2 — protocole de Wald (R = 6, flou gaussien MTF 0,25). "
                 "Bleu : hybride (application) ; noir : bilinéaire (référence basse)",
                 fontsize=10, x=0.01, ha="left")
    fig.savefig(RESULTS / "fig_metrics_by_dataset.png", dpi=130)
    plt.close(fig)

    # 2. Quality vs computing time (small multiples, log time).
    fig, axes = plt.subplots(1, 4, figsize=(15, 4), constrained_layout=True)
    for ax, dataset in zip(axes, DATASETS):
        sub = main[main.dataset == dataset]
        ax.scatter(sub.seconds, sub.SAM_deg, s=36, c=[colour(m) for m in sub.method],
                   edgecolors="white", linewidths=1.5, zorder=3)
        for _, r in sub.iterrows():
            ax.annotate(LABELS[r.method], (r.seconds, r.SAM_deg), xytext=(4, 3),
                        textcoords="offset points", fontsize=7.5, color=ink)
        ax.set_xscale("log")
        ax.set_xlabel("Temps de calcul (s, échelle log)")
        ax.set_ylabel("SAM (°)")
        ax.grid(color="#e5e5e5", linewidth=0.6)
        ax.set_title(DATASET_LABELS[dataset], loc="left")
    fig.suptitle("Qualité spectrale (SAM, plus bas = mieux) en fonction du temps de calcul",
                 fontsize=10, x=0.01, ha="left")
    fig.savefig(RESULTS / "fig_sam_vs_time.png", dpi=130)
    plt.close(fig)

    # 3. Cuprite Al-OH band-depth maps: reference vs a few methods.
    maps_dir = RESULTS / "maps"
    shown = [m for m in ("reference", "bilinear", "hybrid", "sfim", "gsa", "mtf_glp", "hysure",
                         "cnmf") if (maps_dir / f"cuprite_{m}.npz").exists()]
    if len(shown) > 1:
        fig, axes = plt.subplots(2, len(shown), figsize=(2.3 * len(shown), 5.6),
                                 constrained_layout=True)
        for i, feature in enumerate(MAP_FEATURES):
            ref = np.load(maps_dir / "cuprite_reference.npz")[feature].astype(float)
            vmin, vmax = np.nanpercentile(ref, [2, 98])
            for ax, m in zip(axes[i], shown):
                bd = np.load(maps_dir / f"cuprite_{m}.npz")[feature].astype(float)
                image = ax.imshow(bd, cmap="Blues", vmin=vmin, vmax=vmax)
                ok = np.isfinite(bd) & np.isfinite(ref)
                r = np.corrcoef(bd[ok], ref[ok])[0, 1]
                name = "Vérité" if m == "reference" else LABELS[m]
                ax.set_title(name if m == "reference" else f"{name}\nr = {r:.3f}", fontsize=8.5)
                ax.set_xticks([]), ax.set_yticks([])
            axes[i, 0].set_ylabel(metrics.FEATURES[feature].label_fr, fontsize=9)
            fig.colorbar(image, ax=axes[i, -1], shrink=0.8, label="profondeur de bande")
        fig.suptitle("Cuprite — cartes de profondeur de bande (continuum retiré) à 10 m simulés",
                     fontsize=10, x=0.01, ha="left")
        fig.savefig(RESULTS / "fig_cuprite_band_depth.png", dpi=130)
        plt.close(fig)


def summary_tables(df) -> str:
    """Cross-dataset synthesis: mean ranks (main protocol), SAM sensitivity, real EMIT."""
    ok = df[(df.status == "ok") & (df.method != "reference")]
    lines = ["## Synthèse", ""]

    main = ok[(ok.protocol == "gauss") & ok.dataset.isin(list(DATASETS))]
    if not main.empty:
        rank_cols = {"SAM_deg": True, "ERGAS": True, "PSNR_dB": False, "SSIM": False,
                     "Q": False, "sCC": False}
        ranks = []
        for dataset, sub in main.groupby("dataset"):
            r = pd_rank(sub, rank_cols)
            r["dataset"] = dataset
            ranks.append(r)
        import pandas as pd
        ranks = pd.concat(ranks)
        table = ranks.groupby("method")[list(rank_cols)].mean()
        table["rang moyen"] = table.mean(axis=1)
        n_ds = main.groupby("method").dataset.nunique()
        table = table.sort_values("rang moyen")
        lines += ["### Rang moyen sur les jeux publics (protocole `gauss`, 1 = meilleur)", "",
                  "Rang calculé par jeu parmi les méthodes ayant terminé sur ce jeu, puis moyenné.",
                  "", "| Méthode | SAM | ERGAS | PSNR | SSIM | Q | sCC | **Rang moyen** | "
                  "Jeux terminés |", "|" + "---|" * 9]
        for method, r in table.iterrows():
            lines.append(f"| {LABELS[method]} | " + " | ".join(
                f"{r[c]:.1f}" for c in rank_cols) + f" | **{r['rang moyen']:.2f}** | "
                f"{n_ds[method]}/4 |")
        lines.append("")

    tags = [t for t in ("gauss", "box", "gauss_snr30") if t in set(ok.protocol)]
    if len(tags) > 1:
        lines += ["### Sensibilité du SAM (°) au protocole", "",
                  "`gauss` = flou gaussien MTF 0,25 (principal) ; `box` = moyenne de blocs 6 × 6 ; "
                  "`gauss_snr30` = gaussien + bruit 30 dB.", "",
                  "| Méthode | " + " | ".join(f"{DATASET_LABELS[d]} {t}" for d in DATASETS
                                             for t in tags) + " |",
                  "|" + "---|" * (1 + len(DATASETS) * len(tags))]
        for method in METHODS:
            cells = []
            for d in DATASETS:
                for t in tags:
                    v = ok[(ok.protocol == t) & (ok.dataset == d) & (ok.method == method)]
                    cells.append(_fmt(v.SAM_deg.iloc[0], ".3f") if not v.empty else "—")
            if any(c != "—" for c in cells):
                lines.append(f"| {LABELS[method]} | " + " | ".join(cells) + " |")
        lines.append("")
    return "\n".join(lines)


def pd_rank(sub, rank_cols: dict[str, bool]):
    """Rank of each method within one dataset (1 = best) for every metric."""
    out = sub[["method"]].copy()
    for col, lower_is_better in rank_cols.items():
        out[col] = sub[col].rank(ascending=lower_is_better, method="min")
    return out


def build_reports() -> None:
    import pandas as pd

    if not CSV.exists():
        return
    df = pd.read_csv(CSV)
    df["swir_bd"] = swir_bd_mean(df)
    text = summary_tables(df) + "\n\n## Tableaux détaillés\n\n" + markdown_tables(df)
    (RESULTS / "tables.md").write_text(text, encoding="utf-8")
    make_figures(df)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--datasets", nargs="+", default=list(DATASETS), choices=[*DATASETS, *REAL])
    parser.add_argument("--methods", nargs="+", default=[*METHODS, "reference"],
                        choices=[*METHODS, "reference"])
    parser.add_argument("--blur", default="gaussian", choices=["gaussian", "box"])
    parser.add_argument("--snr", type=float, default=None, help="noise SNR in dB (default none)")
    parser.add_argument("--timeout", type=float, default=600.0, help="seconds per run")
    parser.add_argument("--resume", action="store_true", help="skip runs already ok in the CSV")
    parser.add_argument("--figures-only", action="store_true")
    parser.add_argument("--worker", nargs=2, metavar=("DATASET", "METHOD"), help=argparse.SUPPRESS)
    parser.add_argument("--out", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        run_worker(*args.worker, args.blur, args.snr, args.out)
        return
    if not args.figures_only:
        run_all(args)
    build_reports()


if __name__ == "__main__":
    main()
