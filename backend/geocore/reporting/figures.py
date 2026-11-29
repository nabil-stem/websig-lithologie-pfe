"""Report figures for the geologist (matplotlib object API, no pyplot global state: thread-safe
inside Celery workers). French labels, print-ready sizes; every function returns a Figure.

Coordinates are projected metres (the cube CRS, UTM). Shift convention follows Module 3:
``dy > 0`` = south, ``dx > 0`` = east (pixels).
"""

from __future__ import annotations

import io
import math
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass

import matplotlib

matplotlib.use("Agg")
import numpy as np  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Patch, Rectangle  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

from geocore.m4_segmentation.spectral_features import ATMOSPHERIC_GAPS_NM, FEATURES  # noqa: E402

STYLE = {
    "font.family": "DejaVu Sans", "font.size": 9, "axes.titlesize": 10, "axes.titleweight": "bold",
    "axes.labelsize": 9, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": "#d9d9d9", "grid.linewidth": 0.5, "legend.fontsize": 8,
    "legend.frameon": False, "xtick.labelsize": 8, "ytick.labelsize": 8,
    "axes.formatter.use_locale": False,
}
INK, MUTED = "#222222", "#6b6b6b"
STAGE_COLORS = {"data": "#dbe9f6", "process": "#f2f2f2", "filter": "#fdf0d5", "output": "#dcefdc"}


def fr(value: float | None, digits: int = 1) -> str:
    """French number formatting: comma decimal, thin space thousands."""
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "—"
    text = f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")
    return text.replace("-", "−")


def _fr_formatter(digits: int = 0) -> FuncFormatter:
    return FuncFormatter(lambda v, _pos: fr(v, digits))


def render(fig: Figure, fmt: str = "png", dpi: int = 150) -> bytes:
    buf = io.BytesIO()
    with matplotlib.rc_context(STYLE):
        fig.savefig(buf, format=fmt, dpi=dpi, bbox_inches="tight", facecolor="white",
                    metadata={"Creator": "WebSIG lithologie"} if fmt != "png" else None)
    return buf.getvalue()


def _figure(width_in: float, height_in: float) -> Figure:
    with matplotlib.rc_context(STYLE):
        return Figure(figsize=(width_in, height_in), layout="constrained")


# --------------------------------------------------------------------------------------------
# 1. Workflow diagram ("schéma de traitement")


@dataclass
class Stage:
    title: str
    detail: str = ""
    kind: str = "process"   # data | process | filter | output


def workflow_figure(rows: Sequence[tuple[str, Sequence[Stage]]]) -> Figure:
    """Processing chain as rows of boxes; the last box of a row feeds the first of the next."""
    n_cols = max(len(stages) for _, stages in rows)
    box_w, box_h, gap_x, gap_y = 1.0, 0.95, 0.32, 0.7
    width = n_cols * box_w + (n_cols - 1) * gap_x
    height = len(rows) * (box_h + gap_y)
    fig = _figure(min(11.5, 1.55 * n_cols + 0.8), 1.55 * len(rows) + 0.3)
    with matplotlib.rc_context(STYLE):
        ax = fig.add_subplot()
        ax.set_axis_off()
        ax.set_xlim(-0.05, width + 0.05)
        ax.set_ylim(-0.1, height)
        centers: list[list[tuple[float, float]]] = []
        for r, (label, stages) in enumerate(rows):
            y0 = height - (r + 1) * (box_h + gap_y) + gap_y * 0.35
            ax.text(0, y0 + box_h + 0.06, label, ha="left", va="bottom", fontsize=8,
                    color=MUTED, fontweight="bold")
            row_centers = []
            for c, stage in enumerate(stages):
                x0 = c * (box_w + gap_x)
                ax.add_patch(FancyBboxPatch(
                    (x0, y0), box_w, box_h, boxstyle="round,pad=0.0,rounding_size=0.06",
                    facecolor=STAGE_COLORS.get(stage.kind, STAGE_COLORS["process"]),
                    edgecolor="#8c8c8c", linewidth=0.8))
                ax.text(x0 + box_w / 2, y0 + box_h - 0.1, "\n".join(textwrap.wrap(stage.title, 16)),
                        ha="center", va="top", fontsize=7.6, fontweight="bold", color=INK)
                if stage.detail:
                    ax.text(x0 + box_w / 2, y0 + 0.08,
                            "\n".join(textwrap.wrap(stage.detail, 21)[:4]),
                            ha="center", va="bottom", fontsize=6.6, color="#404040",
                            linespacing=1.15)
                row_centers.append((x0, y0))
                if c:
                    ax.add_patch(FancyArrowPatch(
                        (x0 - gap_x + 0.02, y0 + box_h / 2), (x0 - 0.02, y0 + box_h / 2),
                        arrowstyle="-|>", mutation_scale=9, color="#595959", linewidth=0.9))
            centers.append(row_centers)
        for r in range(1, len(centers)):
            (xa, ya), (xb, yb) = centers[r - 1][-1], centers[r][0]
            ax.add_patch(FancyArrowPatch(
                (xa + box_w / 2, ya - 0.02), (xb + box_w / 2, yb + box_h + 0.02),
                connectionstyle="arc3,rad=0.0" if xa == xb else "angle3,angleA=-90,angleB=180",
                arrowstyle="-|>", mutation_scale=9, color="#595959", linewidth=0.9))
        handles = [Patch(facecolor=STAGE_COLORS[k], edgecolor="#8c8c8c", label=v) for k, v in
                   (("data", "Données"), ("process", "Traitement"),
                    ("filter", "Contrainte géologique"), ("output", "Produit"))]
        ax.legend(handles=handles, loc="lower center", ncol=4, bbox_to_anchor=(0.5, -0.12),
                  fontsize=7)
    return fig


# --------------------------------------------------------------------------------------------
# 2. Lithological map


def _nice_length(span_m: float) -> float:
    target = span_m / 5
    for step in (100, 200, 250, 500, 1000, 2000, 2500, 5000, 10_000, 20_000):
        if step >= target:
            return float(step)
    return 50_000.0


def map_figure(
    labels: np.ndarray, extent: tuple[float, float, float, float], names: Sequence[str],
    colors: dict[str, str], *, background: np.ndarray | None = None,
    areas_ha: dict[str, float] | None = None,
    seeds: Sequence[tuple[float, float, str, bool]] = (), crs_label: str = "",
    alpha: float = 0.6, checks: Sequence[tuple[float, float, bool]] = (),
) -> Figure:
    """Classified map over the cube's natural-colour preview.

    `labels` (H, W) codes 1..n (0 = unclassified) covering `extent` (xmin, xmax, ymin, ymax);
    `background` (H', W', 3) float 0–1 covering the same extent; `seeds` (x, y, class, used).
    """
    xmin, xmax, ymin, ymax = extent
    aspect = (ymax - ymin) / max(xmax - xmin, 1)
    fig = _figure(7.2, min(9.5, 6.2 * aspect + 1.4))
    with matplotlib.rc_context(STYLE):
        ax = fig.add_subplot()
        ax.grid(False)
        if background is not None:
            ax.imshow(background, extent=extent, interpolation="bilinear", zorder=0)
        else:
            ax.set_facecolor("#f4f4f4")
        overlay = np.zeros((*labels.shape, 4))
        edges = np.zeros(labels.shape, bool)
        edges[:-1] |= labels[:-1] != labels[1:]
        edges[:, :-1] |= labels[:, :-1] != labels[:, 1:]
        for code, name in enumerate(names, 1):
            sel = labels == code
            rgb = to_rgb(colors[name])
            overlay[sel, :3] = rgb
            overlay[sel, 3] = alpha
            border = edges & sel
            overlay[border, :3] = np.array(rgb) * 0.55
            overlay[border, 3] = 1.0
        ax.imshow(overlay, extent=extent, interpolation="nearest", zorder=1)
        for used in (True, False):
            pts = [s for s in seeds if s[3] is used]
            if not pts:
                continue
            if used:
                ax.scatter([p[0] for p in pts], [p[1] for p in pts], marker="^", s=60,
                           c=[tuple(0.6 * v for v in to_rgb(colors.get(p[2], "#ffffff")))
                              for p in pts], edgecolors="white", linewidths=0.7, zorder=3)
            else:
                ax.scatter([p[0] for p in pts], [p[1] for p in pts], marker="x", s=50,
                           c="#c00000", linewidths=1.2, zorder=3)
        for ok, color in ((True, "#1a9850"), (False, "#d73027")):
            pts = [p for p in checks if p[2] is ok]
            if pts:
                ax.scatter([p[0] for p in pts], [p[1] for p in pts], marker="o", s=34,
                           facecolors=color, edgecolors="white", linewidths=0.8, zorder=4)
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)
        ax.set_aspect("equal")
        km = FuncFormatter(lambda v, _p: fr(v / 1000, 1))
        ax.xaxis.set_major_formatter(km)
        ax.yaxis.set_major_formatter(km)
        ax.set_xlabel(f"Est (km{', ' + crs_label if crs_label else ''})")
        ax.set_ylabel("Nord (km)")
        ax.tick_params(labelsize=7)
        # Scale bar (alternating black/white) and north arrow.
        length = _nice_length(xmax - xmin)
        x0, y0 = xmin + 0.04 * (xmax - xmin), ymin + 0.05 * (ymax - ymin)
        bar_h = 0.012 * (ymax - ymin)
        ax.add_patch(Rectangle((x0 - 0.01 * (xmax - xmin), y0 - 2.2 * bar_h),
                               length + 0.02 * (xmax - xmin), 5.4 * bar_h,
                               facecolor="white", alpha=0.8, edgecolor="none", zorder=4))
        for i in range(4):
            ax.add_patch(Rectangle((x0 + i * length / 4, y0), length / 4, bar_h,
                                   facecolor="black" if i % 2 == 0 else "white",
                                   edgecolor="black", linewidth=0.6, zorder=5))
        label = f"{fr(length / 1000, 1 if length < 1000 else 0)} km"
        ax.text(x0 + length / 2, y0 + 1.6 * bar_h, label, ha="center", va="bottom",
                fontsize=7, zorder=5)
        ax.annotate("N", xy=(0.95, 0.95), xytext=(0.95, 0.84), xycoords="axes fraction",
                    ha="center", va="center", fontsize=9, fontweight="bold",
                    arrowprops={"arrowstyle": "-|>", "color": "black", "lw": 1.2}, zorder=5,
                    bbox={"boxstyle": "circle,pad=0.15", "facecolor": "white", "alpha": 0.8,
                          "edgecolor": "none"})
        handles = []
        for name in names:
            area = "" if not areas_ha else f" — {fr(areas_ha.get(name, 0.0), 1)} ha"
            handles.append(Patch(facecolor=colors[name], edgecolor="#555555", alpha=0.85,
                                 label=f"{name}{area}"))
        if seeds:
            handles.append(Line2D([], [], marker="^", ls="", color="#555555", markersize=8,
                                  markeredgecolor="white", label="Graine utilisée (couleur "
                                  "foncée de sa classe)"))
            if any(not s[3] for s in seeds):
                handles.append(Line2D([], [], marker="x", ls="", color="#c00000",
                                      label="Graine rejetée"))
        if checks:
            handles += [Line2D([], [], marker="o", ls="", color="#1a9850",
                               markeredgecolor="white", label="Contrôle terrain conforme"),
                        Line2D([], [], marker="o", ls="", color="#d73027",
                               markeredgecolor="white", label="Contrôle terrain non conforme")]
        fig.legend(handles=handles, loc="outside lower center", ncol=min(3, len(handles)),
                   fontsize=7.5)
    return fig


# --------------------------------------------------------------------------------------------
# 3. Spectral signatures


def _with_gaps(wl: np.ndarray, *series: np.ndarray):
    """Insert NaN where the wavelength step jumps (removed water-vapour bands) so lines break."""
    if wl.size < 3:
        return (wl, *series)
    step = np.median(np.diff(wl))
    cut = np.where(np.diff(wl) > 3 * step)[0] + 1
    wl2 = np.insert(wl.astype(float), cut, np.nan)
    return (wl2, *(np.insert(s.astype(float), cut, np.nan) for s in series))


def continuum_removed(wl: np.ndarray, spectrum: np.ndarray) -> np.ndarray:
    """Hull quotient: spectrum / upper convex hull (Clark & Roush 1984)."""
    ok = np.isfinite(spectrum)
    x, y = wl[ok], spectrum[ok]
    out = np.full(spectrum.shape, np.nan)
    if x.size < 3:
        return out
    hull: list[int] = []
    for i in range(x.size):          # Andrew's monotone chain, upper hull
        while len(hull) >= 2:
            a, b = hull[-2], hull[-1]
            if (x[b] - x[a]) * (y[i] - y[a]) - (y[b] - y[a]) * (x[i] - x[a]) >= 0:
                hull.pop()
            else:
                break
        hull.append(i)
    cont = np.interp(x, x[hull], y[hull])
    out[ok] = y / np.where(cont > 0, cont, np.nan)
    return out


SHORT_LABELS = {"fe3_900": "Fe³⁺", "cfa_2150": "CFA", "aloh_2205": "Al-OH",
                "sioh_2250": "Si-OH", "co3_2330": "CO₃"}


def _feature_marks(ax, xmin: float, xmax: float, *, labels: bool) -> None:
    for gap in ATMOSPHERIC_GAPS_NM:
        if gap[1] > xmin and gap[0] < xmax:
            ax.axvspan(max(gap[0], xmin), min(gap[1], xmax), color="#ececec", zorder=0, lw=0)
    for feat in FEATURES.values():
        if not xmin <= feat.center_nm <= xmax:
            continue
        ax.axvline(feat.center_nm, color="#9a9a9a", lw=0.8,
                   ls=":" if feat.confidence == "low" else "--", zorder=1)
        if labels:
            short = SHORT_LABELS.get(feat.key, feat.label_fr.split(" (")[0])
            ax.text(feat.center_nm, 1.0, f" {short}", transform=ax.get_xaxis_transform(),
                    rotation=90, ha="right", va="top", fontsize=6.5, color=MUTED)


def spectra_figure(
    wl: np.ndarray, stats: dict[str, dict[str, np.ndarray]], colors: dict[str, str],
) -> Figure:
    """(a) mean reflectance with 10–90 % envelope; (b) SWIR continuum-removed mean spectra."""
    fig = _figure(7.4, 6.4)
    with matplotlib.rc_context(STYLE):
        ax1, ax2 = fig.subplots(2, 1, height_ratios=[1.15, 1])
        for name, s in stats.items():
            x, mean, lo, hi = _with_gaps(wl, s["mean"], s["p10"], s["p90"])
            ax1.fill_between(x, lo, hi, color=colors[name], alpha=0.15, lw=0)
            ax1.plot(x, mean, color=colors[name], lw=1.4, label=f"{name} (n = {s['n']:,})"
                     .replace(",", " "))
        _feature_marks(ax1, float(np.nanmin(wl)), float(np.nanmax(wl)), labels=True)
        ax1.set_xlim(float(np.nanmin(wl)), float(np.nanmax(wl)))
        ax1.set_ylabel("Réflectance")
        ax1.set_title("a) Spectres moyens par classe (enveloppe 10–90 %)", loc="left")
        ax1.yaxis.set_major_formatter(_fr_formatter(2))
        ax1.legend(loc="lower right", ncol=1)
        swir = (wl >= 2000) & (wl <= 2450)
        if swir.sum() >= 5:
            for name, s in stats.items():
                cr = continuum_removed(wl[swir], s["mean"][swir])
                ax2.plot(wl[swir], cr, color=colors[name], lw=1.5, label=name)
            _feature_marks(ax2, 2000, 2450, labels=True)
            ax2.set_xlim(2000, 2450)
        ax2.set_ylabel("Réflectance / continuum")
        ax2.set_xlabel("Longueur d'onde (nm)")
        ax2.set_title("b) SWIR après suppression du continuum (2000–2450 nm)", loc="left")
        ax2.yaxis.set_major_formatter(_fr_formatter(2))
        for ax in (ax1, ax2):
            ax.xaxis.set_major_formatter(_fr_formatter(0))
    return fig


def band_depth_figure(
    depths: dict[str, dict[str, tuple[float, float]]], colors: dict[str, str],
    keys: Sequence[str],
) -> Figure:
    """Grouped bars: median band depth per feature and class, error bar = MAD."""
    names = list(depths)
    fig = _figure(7.4, 3.4)
    with matplotlib.rc_context(STYLE):
        ax = fig.add_subplot()
        width = 0.8 / max(len(names), 1)
        x = np.arange(len(keys))
        for i, name in enumerate(names):
            med = [depths[name].get(k, (np.nan, np.nan))[0] for k in keys]
            mad = [depths[name].get(k, (np.nan, np.nan))[1] for k in keys]
            ax.bar(x - 0.4 + width * (i + 0.5), med, width * 0.92, yerr=mad,
                   color=colors[name], edgecolor="#555555", linewidth=0.5,
                   error_kw={"elinewidth": 0.8, "capsize": 2, "ecolor": "#444444"}, label=name)
        ax.axhline(0, color="#444444", lw=0.7)
        ax.set_xticks(x, ["\n".join(textwrap.wrap(f"{FEATURES[k].label_fr} "
                                                  f"{FEATURES[k].center_nm:.0f} nm", 18))
                          for k in keys])
        ax.set_ylabel("Profondeur de bande\n(1 − R / Rc)")
        ax.yaxis.set_major_formatter(_fr_formatter(2))
        ax.grid(axis="x", visible=False)
        ax.legend(ncol=min(4, len(names)), loc="upper left")
    return fig


# --------------------------------------------------------------------------------------------
# 4. Surfaces and filter balance


def surfaces_figure(classes: Sequence[dict], pixel_ha: float, window_ha: float) -> Figure:
    """(a) final surface per class (% of the window); (b) pixels kept at each pipeline stage."""
    names = [c["name"] for c in classes]
    colors = [c["color"] for c in classes]
    fig = _figure(7.4, 0.55 * len(classes) + 1.9)
    with matplotlib.rc_context(STYLE):
        ax1, ax2 = fig.subplots(1, 2, width_ratios=[1, 1.25])
        y = np.arange(len(names))[::-1]
        areas = [c["final_area_ha"] for c in classes]
        ax1.barh(y, areas, color=colors, edgecolor="#555555", linewidth=0.5)
        for yi, area in zip(y, areas, strict=True):
            pct = 100 * area / window_ha if window_ha else 0
            ax1.text(area, yi, f"  {fr(area, 0)} ha ({fr(pct, 1)} %)", va="center", fontsize=7)
        ax1.set_yticks(y, names)
        ax1.set_xlim(0, max(areas + [1]) * 1.55)
        ax1.set_xlabel("Surface finale (ha)")
        ax1.xaxis.set_major_formatter(_fr_formatter(0))
        ax1.set_title("a) Surface cartographiée", loc="left")
        ax1.grid(axis="y", visible=False)
        stages = (("propagated_px", "Propagé (SAM)", 0.35), ("after_absorption_px",
                  "Après validation SWIR", 0.65), ("final_px", "Final (nettoyé, UMC)", 1.0))
        h = 0.26
        for j, (key, label, alpha) in enumerate(stages):
            vals = [c[key] * pixel_ha for c in classes]
            ax2.barh(y + h * (1 - j), vals, h * 0.95, color=colors, alpha=alpha,
                     edgecolor="#555555", linewidth=0.4, label=label)
        ax2.set_yticks(y, [""] * len(y))
        ax2.set_xlabel("Surface (ha)")
        ax2.xaxis.set_major_formatter(_fr_formatter(0))
        ax2.set_title("b) Effet de chaque contrainte", loc="left")
        ax2.grid(axis="y", visible=False)
        handles = [Patch(facecolor="#7f7f7f", alpha=a, label=lab) for _, lab, a in stages]
        ax2.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=3,
                   fontsize=7)
    return fig


def ndvi_figure(sensitivity: dict[str, float], chosen: float) -> Figure:
    keys = sorted(sensitivity, key=float)
    fig = _figure(3.6, 2.4)
    with matplotlib.rc_context(STYLE):
        ax = fig.add_subplot()
        vals = [100 * sensitivity[k] for k in keys]
        bar_colors = ["#4d8f4d" if abs(float(k) - chosen) < 1e-6 else "#b8d6b8" for k in keys]
        ax.bar([k.replace(".", ",") for k in keys], vals, color=bar_colors, edgecolor="#555555",
               linewidth=0.5)
        for i, v in enumerate(vals):
            ax.text(i, v, f"{fr(v, 2)} %", ha="center", va="bottom", fontsize=7)
        ax.set_xlabel("Seuil NDVI")
        ax.set_ylabel("Zone exclue (%)")
        ax.set_ylim(0, max(vals + [0.5]) * 1.3)
        ax.yaxis.set_major_formatter(_fr_formatter(1))
        ax.grid(axis="x", visible=False)
    return fig


# --------------------------------------------------------------------------------------------
# 5. Registration (Module 3)


def registration_figure(windows: Sequence[dict], resolution_m: float, grid_rows: int,
                        grid_cols: int, shift_east_m: float, shift_north_m: float,
                        rmse_after_m: float | None, model: str) -> Figure:
    """(a) per-window shift vectors over the 60 m grid; (b) shift scatter in metres."""
    fig = _figure(7.4, 3.6)
    with matplotlib.rc_context(STYLE):
        ax1, ax2 = fig.subplots(1, 2, width_ratios=[1.15, 1])
        measured = [w for w in windows if w.get("dx_px") is not None and w.get("reliable")]
        rejected = [w for w in windows if not w.get("reliable")]
        km = resolution_m / 1000
        span = max(grid_rows, grid_cols) * km
        scale = span / 12 / max(  # longest arrow ≈ 1/12 of the extent
            max((math.hypot(w["dx_px"], w["dy_px"]) for w in measured), default=1.0), 1e-6)
        for split, color, label in (("fit", "#1f5fa8", "Ajustement"),
                                    ("holdout", "#d9822b", "Contrôle (hold-out)")):
            sel = [w for w in measured if w.get("split") == split]
            if not sel:
                continue
            xs = [w["col_center_px"] * km for w in sel]
            ys = [(grid_rows - w["row_center_px"]) * km for w in sel]
            ax1.quiver(xs, ys, [w["dx_px"] * scale for w in sel],
                       [-w["dy_px"] * scale for w in sel], angles="xy", scale_units="xy",
                       scale=1, color=color, width=0.006, label=label)
        if rejected:
            ax1.scatter([w["col_center_px"] * km for w in rejected],
                        [(grid_rows - w["row_center_px"]) * km for w in rejected],
                        marker="x", s=14, color="#9a9a9a", label="Fenêtre rejetée")
        ax1.set_xlim(0, grid_cols * km)
        ax1.set_ylim(0, grid_rows * km)
        ax1.set_aspect("equal")
        ax1.set_xlabel("Est (km depuis l'origine de la grille)")
        ax1.set_ylabel("Nord (km)")
        ref = resolution_m / 2
        ax1.set_title(f"a) Décalages par fenêtre (flèches ×{fr(scale / km, 0)})", loc="left")
        ax1.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=3, fontsize=7)
        east = [w["dx_px"] * resolution_m for w in measured]
        north = [-w["dy_px"] * resolution_m for w in measured]
        colors = ["#1f5fa8" if w.get("split") == "fit" else "#d9822b" for w in measured]
        ax2.scatter(east, north, s=14, c=colors, alpha=0.8, edgecolors="none")
        ax2.scatter([shift_east_m], [shift_north_m], marker="*", s=140, color="#c00000",
                    edgecolors="black", linewidths=0.6, zorder=3,
                    label=f"Modèle ({model}) : {fr(shift_east_m)} m E, {fr(shift_north_m)} m N")
        if rmse_after_m:
            from matplotlib.patches import Circle

            ax2.add_patch(Circle((shift_east_m, shift_north_m), rmse_after_m, fill=False,
                                 ls="--", color="#c00000", lw=0.8,
                                 label=f"RMSE après = {fr(rmse_after_m)} m"))
        ax2.axhline(0, color="#444444", lw=0.6)
        ax2.axvline(0, color="#444444", lw=0.6)
        lim = max([abs(v) for v in east + north] + [ref, (rmse_after_m or 0) * 1.3,
                   abs(shift_east_m) * 1.3, abs(shift_north_m) * 1.3]) * 1.12
        ax2.set_xlim(-lim, lim)
        ax2.set_ylim(-lim, lim)
        ax2.set_aspect("equal")
        ax2.set_xlabel("Décalage Est (m)")
        ax2.set_ylabel("Décalage Nord (m)")
        ax2.set_title("b) Dispersion des décalages", loc="left")
        ax2.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), fontsize=7)
    return fig


# --------------------------------------------------------------------------------------------
# 6. Field validation


def accuracy_figure(per_class: dict, colors: dict[str, str], overall: float | None,
                    overall_ci: Sequence[float] | None, target: float) -> Figure:
    """User's accuracy (Wilson 95 % CI) and producer's accuracy per class, with the target."""
    names = [n for n, v in per_class.items() if v["map_points"]]
    fig = _figure(7.4, 0.5 * len(names) + 1.8)
    with matplotlib.rc_context(STYLE):
        ax = fig.add_subplot()
        y = np.arange(len(names))[::-1]
        h = 0.36
        ua = [100 * (per_class[n]["users_accuracy"] or 0) for n in names]
        pa = [100 * (per_class[n]["producers_accuracy"] or 0) for n in names]
        ci = [per_class[n]["users_accuracy_ci95"] or [0, 0] for n in names]
        err = [[max(0.0, u - 100 * c[0]) for u, c in zip(ua, ci, strict=True)],
               [max(0.0, 100 * c[1] - u) for u, c in zip(ua, ci, strict=True)]]
        cols = [colors.get(n, "#9a9a9a") for n in names]
        ax.barh(y + h / 2, ua, h, color=cols, edgecolor="#555555", linewidth=0.5, xerr=err,
                error_kw={"elinewidth": 0.8, "capsize": 2}, label="Utilisateur (± IC 95 %)")
        ax.barh(y - h / 2, pa, h, color=cols, alpha=0.45, edgecolor="#555555", linewidth=0.5,
                hatch="///", label="Producteur")
        ax.axvline(100 * target, color="#c00000", ls="--", lw=1,
                   label=f"Objectif {fr(100 * target, 0)} %")
        if overall is not None:
            label = f"Globale pondérée {fr(100 * overall, 1)} %"
            if overall_ci:
                ax.axvspan(100 * overall_ci[0], 100 * overall_ci[1], color="#4d4d4d", alpha=0.08)
                label += f" (IC {fr(100 * overall_ci[0], 0)}–{fr(100 * overall_ci[1], 0)} %)"
            ax.axvline(100 * overall, color="#4d4d4d", lw=1.2, label=label)
        ax.set_yticks(y, names)
        ax.set_xlim(0, 105)
        ax.set_xlabel("Précision (%)")
        ax.grid(axis="y", visible=False)
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.25), ncol=2, fontsize=7)
    return fig
