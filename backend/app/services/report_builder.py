"""Geologist's report: gathers a segmentation job (+ its registration job), draws the figures,
writes a self-contained HTML report and a ZIP « dossier » (PNG 300 dpi, SVG, CSV, GIS layers).

Reads only windows of the fused COG (pixel budget), never the full cube.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from collections.abc import Callable
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import rasterio
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.windows import from_bounds

from app.services.jobs import job_dir
from geocore.io.cube import read_cube_window
from geocore.m4_segmentation.field_validation import norm
from geocore.m4_segmentation.spectral_features import FEATURES, band_depth
from geocore.reporting import figures as F
from geocore.reporting.document import FigureRef, ReportContext, build_html, window_area_ha

HTML_NAME = "rapport.html"
ZIP_NAME = "rapport_lithologique.zip"
META_NAME = "rapport_meta.json"
SAMPLE_PER_CLASS = 20_000
BACKGROUND_MAX_SIDE = 1400
Progress = Callable[[float, str, str], None]


def _read_json(path: Path) -> dict | None:
    return json.loads(path.read_text("utf-8")) if path.is_file() else None


def _site_label(reg: dict | None, bounds: list[float]) -> str:
    try:
        from app.services.catalog import load_sites

        sites = load_sites()
    except Exception:   # noqa: BLE001 — the label is cosmetic
        sites = {}
    if reg:
        key = reg["inputs"]["hsi"]["scene_id"].split("_", 2)[-1]
        if key in sites:
            return f"{sites[key]['name']} — {sites[key]['basin']}"
    lon, lat = (bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2
    for site in sites.values():
        w, s, e, n = site["bbox"]
        if w <= lon <= e and s <= lat <= n:
            return f"{site['basin']} (≈ {lat:.3f}° N, {abs(lon):.3f}° O)"
    return f"≈ {lat:.3f}° N, {abs(lon):.3f}° O"


def _background(preview: Path, extent, crs: str) -> np.ndarray | None:
    if not preview.is_file():
        return None
    xmin, xmax, ymin, ymax = extent
    with rasterio.open(preview) as src:
        if str(src.crs) != crs:
            return None
        win = from_bounds(xmin, ymin, xmax, ymax, transform=src.transform)
        scale = max(win.width, win.height) / BACKGROUND_MAX_SIDE
        scale = max(scale, 1)
        shape = (3, max(1, round(win.height / scale)), max(1, round(win.width / scale)))
        rgb = src.read([1, 2, 3], window=win, out_shape=shape, boundless=True, fill_value=0,
                       resampling=Resampling.average)
    out = np.moveaxis(rgb.astype("float32"), 0, -1)
    nodata = (rgb == 0).all(axis=0)
    out = np.clip((out - 1) / 254, 0, 1)
    out[nodata] = 1.0
    return out


def _labels_on(win, labels: np.ndarray, mask_t) -> np.ndarray:
    """Nearest mask class at each pixel centre of the spectral window."""
    a, _, c, _, e, f = win.transform
    h, w = win.data.shape[1:]
    xs = c + a * (np.arange(w) + 0.5)
    ys = f + e * (np.arange(h) + 0.5)
    ma, _, mc, _, me, mf = mask_t
    cols = np.floor((xs - mc) / ma).astype(int)
    rows = np.floor((ys - mf) / me).astype(int)
    ok_c, ok_r = (cols >= 0) & (cols < labels.shape[1]), (rows >= 0) & (rows < labels.shape[0])
    out = labels[np.clip(rows, 0, labels.shape[0] - 1)][:, np.clip(cols, 0, labels.shape[1] - 1)]
    out[~ok_r, :] = 0
    out[:, ~ok_c] = 0
    return out


def class_spectra(cog: Path, meta: dict, labels: np.ndarray, mask_t, names: list[str],
                  max_pixels: int = 400_000):
    """Per-class mean / p10 / p90 reflectance and band depths (median, MAD) on final pixels."""
    hsi = [b["index"] for b in meta["bands"] if b["source"] == "HSI"]
    a, _, c, _, e, f = mask_t
    h, w = labels.shape
    bounds = (c, f + e * h, c + a * w, f)
    win = read_cube_window(cog, meta, bounds, hsi, max_pixels=max_pixels)
    lab = _labels_on(win, labels, mask_t)
    wl = win.wavelengths_nm
    order = np.argsort(wl)
    wl, cube = wl[order], win.data[order]
    rng = np.random.default_rng(0)
    stats, depths = {}, {}
    for code, name in enumerate(names, 1):
        px = cube[:, lab == code].T
        px = px[np.isfinite(px).all(axis=1)]
        if not len(px):
            continue
        n = len(px)
        if n > SAMPLE_PER_CLASS:
            px = px[rng.choice(n, SAMPLE_PER_CLASS, replace=False)]
        stats[name] = {"mean": px.mean(axis=0), "p10": np.percentile(px, 10, axis=0),
                       "p90": np.percentile(px, 90, axis=0), "n": n}
        depths[name] = {}
        for key, feat in FEATURES.items():
            try:
                d = band_depth(wl, px, feat)
            except ValueError:
                continue
            d = d[np.isfinite(d)]
            if d.size:
                med = float(np.median(d))
                depths[name][key] = (med, float(np.median(np.abs(d - med))))
    return wl, stats, depths


def _windows(csv_path: Path) -> list[dict]:
    if not csv_path.is_file():
        return []
    rows = []
    with csv_path.open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            num = {k: (float(v) if v not in ("", None) else None) for k, v in r.items()
                   if k not in ("reliable", "split")}
            rows.append({**num, "reliable": r.get("reliable") == "True", "split": r.get("split")})
    return rows


def _workflow(seg: dict, reg: dict | None) -> list:
    p, classes = seg["params"], seg["classes"]
    rows = []
    if reg:
        hsi, msi = reg["inputs"]["hsi"], reg["inputs"]["msi"]
        s, fus = reg["shift_at_center"], reg.get("fusion") or {}
        rows.append(("Module 3 — recalage", [
            F.Stage("EMIT L3 réflectance", f"{hsi['acquired_at'][:10]} · 60 m · VNIR-SWIR", "data"),
            F.Stage("Sentinel-2 L2A", f"{msi['acquired_at'][:10]} · 10 m · référence", "data"),
            F.Stage("Corrélation de phase", f"fenêtres {reg['windows']['reliable']}/"
                    f"{reg['windows']['total']} · {reg['model']['kind']}", "process"),
            F.Stage("Décalage corrigé", f"{F.fr(s['east_m'])} m E, {F.fr(s['north_m'])} m N · "
                    f"hold-out {F.fr(reg['holdout']['holdout_residual_m'])} m", "process"),
            F.Stage("Tenseur fusionné COG", f"{fus.get('band_count', '?')} bandes · 10 m · "
                    "une seule interpolation", "output"),
        ]))
    used = sum(c["seeds_used"] for c in classes)
    method = "Random Walker" if p["method"] == "random_walker" else "Croissance de région"
    rows.append(("Module 4 — segmentation", [
        F.Stage("Graines du géologue", f"{used} graines · {len(classes)} classes", "data"),
        F.Stage("Exclusion végétation", f"NDVI > {F.fr(p['ndvi_max'], 2)}" if p["ndvi_exclusion"]
                else "désactivée", "filter"),
        F.Stage(f"Propagation · {method}", seg["method"]["threshold_label"], "process"),
        F.Stage("Validation creux SWIR", ", ".join(FEATURES[k].label_fr.split(" (")[0]
                for k in p["absorption_keys"]) if p["absorption_validation"] else "désactivée",
                "filter"),
        F.Stage("Nettoyage", f"morphologie · unité min. {F.fr(p['min_area_ha'], 1)} ha", "filter"),
        F.Stage("Polygones", f"{sum(c['polygons'] for c in classes)} polygones · "
                f"{F.fr(sum(c['final_area_ha'] for c in classes), 0)} ha · GPKG/SHP", "output"),
    ]))
    return rows


def _same(mapped: str, observed: str) -> bool:
    return norm(mapped) == norm(observed)


def _csv_bytes(df: pd.DataFrame) -> bytes:
    """French Excel friendly: « ; » separator, decimal comma, UTF-8 BOM."""
    return df.to_csv(sep=";", decimal=",", index=False).encode("utf-8-sig")


def build_report(seg_job_id: str, *, title: str, author: str = "", organisation: str = "",
                 notes: str = "", out_dir: Path, progress: Progress = lambda *_: None) -> dict:
    seg_dir = job_dir(seg_job_id)
    seg = _read_json(seg_dir / "segmentation_report.json")
    if seg is None:
        raise ValueError("Segmentation introuvable ou pas encore terminée")
    cube_dir = job_dir(seg["cube_job_id"])
    reg = _read_json(cube_dir / "report.json")
    meta = _read_json(cube_dir / "fused_cube_bands.json")
    names = [c["name"] for c in seg["classes"]]
    colors = {c["name"]: c["color"] for c in seg["classes"]}

    progress(0.05, "lecture", "Lecture du masque de classes")
    with rasterio.open(seg_dir / seg["files"]["mask"]) as src:
        labels = src.read(1)
        mask_t = tuple(src.transform)[:6]
        crs = str(src.crs)
    a, _, c, _, e, f = mask_t
    extent = (c, c + a * labels.shape[1], f + e * labels.shape[0], f)
    to_crs = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    seeds = []
    seeds_path = seg_dir / seg["files"]["seeds"]
    seed_feats = (_read_json(seeds_path) or {}).get("features", [])
    for feat in seed_feats:
        lon, lat = feat["geometry"]["coordinates"]
        x, y = to_crs.transform(lon, lat)
        seeds.append((x, y, feat["properties"]["class_name"], bool(feat["properties"]["used"])))

    validation = _read_json(seg_dir / "validation_terrain.json")
    checks = []
    if validation:
        to_map = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        for o in validation.get("observations", []):
            x, y = to_map.transform(o["lon"], o["lat"])
            col, row = int((x - c) // a), int((y - f) // e)
            if 0 <= row < labels.shape[0] and 0 <= col < labels.shape[1]:
                code = int(labels[row, col])
                mapped = names[code - 1] if code else "Non classé"
                checks.append((x, y, _same(mapped, o["observed"])))

    progress(0.15, "spectres", "Spectres moyens et profondeurs de bande par classe")
    wl, stats, depths = np.array([]), {}, {}
    if meta and (cube_dir / "fused_cube.tif").is_file():
        wl, stats, depths = class_spectra(cube_dir / "fused_cube.tif", meta, labels, mask_t, names,
                                          max_pixels=seg["params"]["max_pixels"])

    progress(0.45, "figures", "Dessin des figures")
    pixel_ha = seg["window"]["resolution_m"] ** 2 / 10_000
    crs_label = crs.replace("EPSG:32629", "UTM 29N").replace("EPSG:32630", "UTM 30N")
    figs: list[tuple[str, str, str, object]] = [
        ("workflow", "Chaîne de traitement",
         "Des images brutes aux polygones : chaque contrainte géologique retire des pixels, "
         "comptés au § 5.", F.workflow_figure(_workflow(seg, reg))),
    ]
    if reg:
        wins = _windows(cube_dir / "windows.csv")
        if wins:
            s = reg["shift_at_center"]
            figs.append(("registration", "Recalage EMIT → Sentinel-2",
                         "a) décalage mesuré dans chaque fenêtre de 128 px (bleu : ajustement, "
                         "orange : contrôle hold-out, croix : rejetée) ; b) décalages en mètres, "
                         "étoile = modèle retenu, cercle = RMSE après correction.",
                         F.registration_figure(wins, reg["grid"]["resolution_m"],
                                               reg["grid"]["rows"], reg["grid"]["cols"],
                                               s["east_m"], s["north_m"],
                                               reg["rmse"].get("after_m"), reg["model"]["kind"])))
    figs.append(("map", "Carte lithologique semi-automatique",
                 f"Classes propagées depuis les graines sur fond Sentinel-2 / EMIT en couleurs "
                 f"naturelles ; coordonnées {crs_label}. Résolution native HSI 60 m.",
                 F.map_figure(labels, extent, names, colors,
                              background=_background(cube_dir / "preview_rgb.tif", extent, crs),
                              areas_ha={c["name"]: c["final_area_ha"] for c in seg["classes"]},
                              seeds=seeds, crs_label=crs_label, checks=checks)))
    figs.append(("surfaces", "Surfaces et effet des contraintes",
                 "a) surface finale par classe et part de la zone traitée ; b) surface après "
                 "chaque étape (propagation SAM, validation des creux SWIR, nettoyage).",
                 F.surfaces_figure(seg["classes"], pixel_ha, window_area_ha(seg))))
    if stats:
        figs.append(("spectra", "Signatures spectrales des classes",
                     "Bandes grisées : absorption atmosphérique (vapeur d'eau), sans données. "
                     "Tirets : creux diagnostiques (ADR-001) ; pointillés : indice faible.",
                     F.spectra_figure(wl, stats, colors)))
    keys = [k for k in ("fe3_900", "cfa_2150", "aloh_2205", "sioh_2250", "co3_2330")
            if any(k in d for d in depths.values())]
    if keys:
        figs.append(("band_depths", "Profondeurs de bande diagnostiques",
                     "Médiane par classe, barre d'erreur = écart absolu médian. Valeur proche "
                     "de 0 : pas d'absorption à cette longueur d'onde.",
                     F.band_depth_figure(depths, colors, keys)))
    if validation:
        figs.append(("validation", "Précisions mesurées sur le terrain",
                     "Barres pleines : précision utilisateur (IC 95 % de Wilson) ; hachurées : "
                     "précision producteur pondérée ; trait plein : précision globale pondérée "
                     "par les surfaces (zone grisée = IC 95 %) ; tirets : objectif.",
                     F.accuracy_figure(validation["per_class"],
                                       {**colors, "Non classé": "#bdbdbd"},
                                       validation["overall_accuracy_area_weighted"],
                                       validation.get("overall_accuracy_area_weighted_ci95"),
                                       validation["target"])))
    sens = seg["excluded"].get("ndvi_fraction_by_threshold") or {}
    if sens:
        figs.append(("ndvi", "Sensibilité du masque de végétation",
                     f"Part de la zone exclue selon le seuil NDVI (seuil appliqué : "
                     f"{F.fr(seg['params']['ndvi_max'], 2)}, en foncé).",
                     F.ndvi_figure(sens, seg["params"]["ndvi_max"])))

    progress(0.65, "rendu", "Rendu des figures (PNG 300 dpi, SVG)")
    refs, hires = {}, {}
    for number, (key, ftitle, caption, fig) in enumerate(figs, 1):
        refs[key] = FigureRef(key, ftitle, caption, F.render(fig, "png", 140), number,
                              width_pct=55 if key == "ndvi" else 100)
        hires[f"figures/{number:02d}_{key}.png"] = F.render(fig, "png", 300)
        hires[f"figures/{number:02d}_{key}.svg"] = F.render(fig, "svg")

    progress(0.85, "document", "Assemblage du rapport")
    data_files = _data_tables(seg, wl, stats, depths, seed_feats)
    if validation:
        data_files["donnees/validation_terrain.csv"] = _csv_bytes(pd.DataFrame(
            validation["observations"]))
    if reg and (cube_dir / "windows.csv").is_file():
        data_files["donnees/recalage_fenetres.csv"] = (cube_dir / "windows.csv").read_bytes()
    gis = {f"sig/{seg['files'][k]}": seg_dir / seg["files"][k]
           for k in ("gpkg", "geojson", "shp", "mask", "seeds", "report")}
    files = [(HTML_NAME, "ce rapport (s'ouvre dans un navigateur, imprimable en PDF)"),
             ("figures/*.png · *.svg", "figures en 300 dpi et vectorielles (Word, Inkscape)"),
             ("donnees/*.csv", "tableaux des figures (séparateur « ; », virgule décimale)"),
             ("sig/", "couches SIG : GeoPackage, Shapefile, GeoJSON, masque GeoTIFF, graines")]
    try:
        software = f"WebSIG lithologie {version('websig-lithologie-backend')}"
    except PackageNotFoundError:
        software = "WebSIG lithologie"
    now = datetime.now(ZoneInfo("Africa/Casablanca"))
    ctx = ReportContext(
        title=title, author=author, organisation=organisation,
        generated_at=now.strftime("%d/%m/%Y %H:%M") + " (heure du Maroc)",
        site=_site_label(reg, seg["window"]["bounds_wgs84"]),
        bounds_wgs84=seg["window"]["bounds_wgs84"], segmentation=seg, registration=reg,
        seeds=[ft["properties"] for ft in seed_feats], depths=depths, notes=notes,
        validation=validation,
        figures=refs, files=files,
        software=f"{software} · matplotlib {version('matplotlib')} · généré le "
                 f"{now.isoformat(timespec='seconds')}")
    page = build_html(ctx)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / HTML_NAME).write_text(page, "utf-8")
    with zipfile.ZipFile(out_dir / ZIP_NAME, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(HTML_NAME, page)
        for name, blob in {**hires, **data_files}.items():
            zf.writestr(name, blob)
        for name, path in gis.items():
            if path.is_file():
                zf.write(path, name)
        zf.writestr("LISEZMOI.txt", _readme(ctx, list(hires) + list(data_files)))
    summary = {
        "segmentation_job_id": seg_job_id, "title": title, "author": author,
        "figures": [{"number": r.number, "key": r.key, "title": r.title} for r in
                    sorted(refs.values(), key=lambda r: r.number)],
        "files": {"html": HTML_NAME, "zip": ZIP_NAME},
        "zip_size_bytes": (out_dir / ZIP_NAME).stat().st_size,
    }
    (out_dir / META_NAME).write_text(json.dumps(summary, ensure_ascii=False, indent=2), "utf-8")
    progress(1.0, "terminé", "Rapport prêt")
    return summary


def _data_tables(seg, wl, stats, depths, seed_feats) -> dict[str, bytes]:
    total = window_area_ha(seg)
    out = {"donnees/classes.csv": _csv_bytes(pd.DataFrame([{
        "classe": c["name"], "couleur": c["color"], "graines_donnees": c["seeds_given"],
        "graines_utilisees": c["seeds_used"], "pixels_propages": c["propagated_px"],
        "pixels_apres_swir": c["after_absorption_px"], "pixels_finaux": c["final_px"],
        "surface_ha": c["final_area_ha"],
        "part_zone_pct": round(100 * c["final_area_ha"] / total, 3) if total else None,
        "polygones": c["polygons"], "sam_moyen_deg": c["mean_sam_deg"]}
        for c in seg["classes"]]))}
    if stats:
        cols = {"longueur_onde_nm": np.round(wl, 2)}
        for name, s in stats.items():
            for k in ("mean", "p10", "p90"):
                cols[f"{name} {dict(mean='moyenne', p10='p10', p90='p90')[k]}"] = np.round(
                    s[k], 5)
        out["donnees/spectres_moyens.csv"] = _csv_bytes(pd.DataFrame(cols))
    if depths:
        out["donnees/profondeurs_bandes.csv"] = _csv_bytes(pd.DataFrame([
            {"classe": n, "creux": FEATURES[k].label_fr, "centre_nm": FEATURES[k].center_nm,
             "mediane": round(v[0], 5), "mad": round(v[1], 5)}
            for n, d in depths.items() for k, v in d.items()]))
    if seed_feats:
        reasons = {(r["lon"], r["lat"], r["class_name"]): r["reason"]
                   for r in seg["seeds_rejected"]}
        out["donnees/graines.csv"] = _csv_bytes(pd.DataFrame([{
            "id": ft["properties"].get("id"), "classe": ft["properties"]["class_name"],
            "lon": ft["geometry"]["coordinates"][0], "lat": ft["geometry"]["coordinates"][1],
            "source": ft["properties"].get("source"), "utilisee": ft["properties"]["used"],
            "motif_rejet": reasons.get((ft["geometry"]["coordinates"][0],
                                        ft["geometry"]["coordinates"][1],
                                        ft["properties"]["class_name"]), "")}
            for ft in seed_feats]))
    return out


def _readme(ctx: ReportContext, names: list[str]) -> str:
    buf = io.StringIO()
    buf.write(f"{ctx.title}\n{'=' * len(ctx.title)}\n\n")
    buf.write(f"Auteur : {ctx.author or '—'}\nDate : {ctx.generated_at}\nSite : {ctx.site}\n\n")
    buf.write("Ouvrir rapport.html dans un navigateur ; Imprimer → Enregistrer en PDF.\n")
    buf.write("Les CSV utilisent « ; » et la virgule décimale (Excel en français).\n\n")
    buf.write("Fichiers :\n" + "".join(f"  {n}\n" for n in sorted(names)))
    buf.write("\nStatut : document de travail — polygones « compatibles » avec les graines, non "
              "validés par la vérité terrain.\n")
    return buf.getvalue()
