"""Self-contained HTML report (figures inlined as base64 PNG, print CSS for A4 / « Enregistrer en
PDF »). Pure functions: the caller gathers the data; everything user-supplied is escaped."""

from __future__ import annotations

import base64
import html
from collections.abc import Sequence
from dataclasses import dataclass, field

from geocore.m4_segmentation.spectral_features import FEATURES

from .figures import fr


@dataclass
class FigureRef:
    key: str
    title: str
    caption: str
    png: bytes
    number: int = 0
    width_pct: int = 100   # small charts are not stretched to the page width


@dataclass
class ReportContext:
    title: str
    author: str
    organisation: str
    generated_at: str
    site: str
    bounds_wgs84: Sequence[float]
    segmentation: dict
    registration: dict | None
    seeds: list[dict]
    depths: dict[str, dict[str, tuple[float, float]]]
    notes: str
    validation: dict | None = None
    figures: dict[str, FigureRef] = field(default_factory=dict)
    files: list[tuple[str, str]] = field(default_factory=list)
    software: str = ""


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def notes_html(text: str) -> str:
    """Geologist's free text → paragraphs and « - » bullet lists (no HTML accepted)."""
    blocks, out = [b for b in text.replace("\r\n", "\n").split("\n\n") if b.strip()], []
    for block in blocks:
        lines = [ln.rstrip() for ln in block.split("\n") if ln.strip()]
        if all(ln.lstrip().startswith(("- ", "• ", "* ")) for ln in lines):
            items = "".join(f"<li>{esc(ln.lstrip()[2:])}</li>" for ln in lines)
            out.append(f"<ul>{items}</ul>")
        elif lines[0].startswith("#"):
            out.append(f"<h3>{esc(lines[0].lstrip('#').strip())}</h3>")
            if lines[1:]:
                out.append(f"<p>{'<br>'.join(esc(ln) for ln in lines[1:])}</p>")
        else:
            out.append(f"<p>{'<br>'.join(esc(ln) for ln in lines)}</p>")
    return "\n".join(out)


def window_area_ha(seg: dict) -> float:
    w = seg["window"]
    return w["width"] * w["height"] * w["resolution_m"] ** 2 / 10_000


DIAGNOSTIC_KEYS = ("co3_2330", "aloh_2205", "sioh_2250", "fe3_900")
FLAT_DEPTH = 0.02


def synthesis(ctx: ReportContext) -> list[str]:
    """Factual summary sentences generated from the numbers (cautious wording: « compatible »)."""
    seg, out = ctx.segmentation, []
    total = window_area_ha(seg)
    mapped = sum(c["final_area_ha"] for c in seg["classes"])
    out.append(f"{fr(mapped, 0)} ha cartographiés sur une zone de {fr(total, 0)} ha "
               f"({fr(100 * mapped / total if total else 0, 1)} %), en "
               f"{len(seg['classes'])} classes, par {_method(seg)}.")
    for c in seg["classes"]:
        d = ctx.depths.get(c["name"], {})
        cand = [(k, d[k][0]) for k in DIAGNOSTIC_KEYS if k in d and d[k][0] == d[k][0]]
        sentence = (f"« {c['name']} » : {fr(c['final_area_ha'], 1)} ha en {c['polygons']} "
                    f"polygone(s), SAM moyen {fr(c['mean_sam_deg'], 2)}°")
        if cand:
            key, depth = max(cand, key=lambda kv: kv[1])
            if depth < FLAT_DEPTH:
                sentence += (f" ; spectre SWIR peu contrasté (aucun creux > {fr(FLAT_DEPTH, 2)}), "
                             "ce qui est attendu pour un niveau phosphaté propre")
            else:
                sentence += (f" ; creux dominant {FEATURES[key].label_fr} à "
                             f"{FEATURES[key].center_nm:.0f} nm (profondeur {fr(depth, 3)})")
        out.append(sentence + ".")
    for key in ("co3_2330", "aloh_2205"):
        vals = [(n, d[key][0]) for n, d in ctx.depths.items()
                if key in d and d[key][0] == d[key][0]]
        if len(vals) >= 2:
            hi, lo = max(vals, key=lambda kv: kv[1]), min(vals, key=lambda kv: kv[1])
            if hi[1] > FLAT_DEPTH and lo[1] > 0 and hi[1] / lo[1] >= 1.5:
                out.append(f"Le creux {FEATURES[key].label_fr} est {fr(hi[1] / lo[1], 1)} fois "
                           f"plus profond pour « {hi[0]} » ({fr(hi[1], 3)}) que pour « {lo[0]} » "
                           f"({fr(lo[1], 3)}) : contraste spectral net entre ces classes.")
    reg = ctx.registration
    if reg:
        s, acc = reg["shift_at_center"], (reg.get("absolute_accuracy") or {}).get("indicative_m")
        out.append(f"Recalage EMIT → Sentinel-2 : décalage de {fr(s['east_m'])} m vers l'est et "
                   f"{fr(s['north_m'])} m vers le nord (modèle {reg['model']['kind']}), résidu "
                   f"hold-out {fr(reg['holdout']['holdout_residual_m'])} m ; précision absolue "
                   f"indicative ≈ {fr(acc)} m.")
    sens = seg["excluded"].get("ndvi_fraction_by_threshold") or {}
    if sens:
        out.append(f"Végétation : {fr(100 * sens.get('0.3', 0), 2)} % de la zone au-dessus de "
                   f"NDVI 0,3 (de {fr(100 * sens.get('0.4', 0), 2)} % à "
                   f"{fr(100 * sens.get('0.2', 0), 2)} % selon le seuil 0,4–0,2).")
    val = ctx.validation
    if val and val.get("overall_accuracy_area_weighted") is not None:
        ci = val.get("overall_accuracy_area_weighted_ci95") or [None, None]
        verdict = "atteint" if val["meets_target"] else "non atteint"
        out.append(f"Validation de terrain : {val['n_points']} points ; précision globale "
                   f"pondérée {fr(100 * val['overall_accuracy_area_weighted'], 1)} % "
                   f"(IC 95 % : {fr(100 * ci[0], 1)}–{fr(100 * ci[1], 1)} %) — objectif "
                   f"{fr(100 * val['target'], 0)} % {verdict}.")
    else:
        out.append("Pas encore de validation de terrain : la précision thématique n'est pas "
                   "mesurée (voir § 7).")
    rejected = len(seg["seeds_rejected"])
    used = sum(c["seeds_used"] for c in seg["classes"])
    out.append(f"{used} graine(s) utilisée(s), {rejected} rejetée(s)"
               + (" — voir § 8." if rejected else "."))
    return out


def _method(seg: dict) -> str:
    m = seg["method"]
    name = "Random Walker" if m["method"] == "random_walker" else "croissance de région"
    metric = "SAM" if m["metric"] == "sam" else "distance pondérée"
    return f"{name} ({metric}, seuil {m['threshold_label']})"


def _figure(ctx: ReportContext, key: str) -> str:
    f = ctx.figures.get(key)
    if f is None:
        return ""
    data = base64.b64encode(f.png).decode("ascii")
    return (f'<figure id="fig-{esc(key)}" style="max-width:{int(f.width_pct)}%">'
            f'<img src="data:image/png;base64,{data}" '
            f'alt="{esc(f.title)}"><figcaption><strong>Figure {f.number} — {esc(f.title)}.'
            f"</strong> {esc(f.caption)}</figcaption></figure>")


def _table(headers: Sequence[str], rows: Sequence[Sequence], *, num_from: int = 1,
           caption: str = "") -> str:
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f'<td class="{"num" if i >= num_from else ""}">{c}</td>'
                         for i, c in enumerate(row)) + "</tr>" for row in rows)
    cap = f"<caption>{esc(caption)}</caption>" if caption else ""
    return f"<table>{cap}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _dot(color: str) -> str:
    return f'<span class="dot" style="background:{esc(color)}"></span>'


CSS = """
:root{--ink:#1f1f1f;--muted:#5f5f5f;--line:#d0d0d0;--accent:#8a5a00}
*{box-sizing:border-box}body{font:10.5pt/1.5 "Segoe UI",Roboto,"DejaVu Sans",sans-serif;
color:var(--ink);max-width:190mm;margin:0 auto;padding:12mm 8mm;background:#fff}
h1{font-size:19pt;margin:0 0 2mm;line-height:1.2}h2{font-size:13.5pt;margin:9mm 0 3mm;
border-bottom:1.5px solid var(--ink);padding-bottom:1mm}h3{font-size:11pt;margin:5mm 0 2mm}
.subtitle{color:var(--muted);margin:0 0 5mm}.meta{width:100%;margin:0 0 4mm}
.meta th{text-align:left;width:34mm;color:var(--muted);font-weight:600}
.status{border:1.5px solid var(--accent);background:#fff7e6;padding:3mm 4mm;margin:4mm 0;
border-radius:2mm}.status strong{color:var(--accent)}
table{border-collapse:collapse;width:100%;margin:2mm 0 4mm;font-size:9pt;break-inside:avoid}
th,td{border-bottom:1px solid var(--line);padding:1.2mm 2mm;text-align:left;vertical-align:top}
thead th{border-bottom:1.5px solid var(--ink);background:#f6f6f6}td.num{text-align:right;
font-variant-numeric:tabular-nums;white-space:nowrap}caption{caption-side:bottom;text-align:left;
color:var(--muted);font-size:8.5pt;padding-top:1mm}
figure{margin:4mm 0 6mm;break-inside:avoid}figure img{width:100%;height:auto;display:block;
border:1px solid #eee}figcaption{font-size:8.8pt;color:#333;margin-top:1.5mm}
.dot{display:inline-block;width:3mm;height:3mm;border-radius:50%;margin-right:1.5mm;
vertical-align:-0.3mm;border:1px solid #555}.notes{border-left:3px solid var(--ink);
padding:1mm 0 1mm 4mm}.empty{color:var(--muted);font-style:italic}.toc{columns:2;font-size:9.5pt}
.toc a{color:inherit;text-decoration:none}.small{font-size:8.5pt;color:var(--muted)}
code{font-size:8.5pt;background:#f3f3f3;padding:0 1mm;border-radius:1mm;word-break:break-all}
.print-hint{background:#eef4fb;border:1px solid #c9dcf0;padding:2mm 4mm;font-size:9pt}
@page{size:A4;margin:14mm 12mm 16mm}
@page{@bottom-right{content:counter(page) " / " counter(pages);font-size:8pt;color:#777}}
@media print{body{padding:0;max-width:none}.print-hint{display:none}h2{break-after:avoid}
section.major{break-before:page}a{color:inherit}}
"""


def build_html(ctx: ReportContext) -> str:
    seg, reg = ctx.segmentation, ctx.registration
    b = ctx.bounds_wgs84
    sections: list[str] = []

    # 1. Synthèse ----------------------------------------------------------------------------
    sections.append("<section id='s1'><h2>1. Synthèse</h2><ul>"
                    + "".join(f"<li>{esc(s)}</li>" for s in synthesis(ctx)) + "</ul></section>")
    # 2. Interprétation ---------------------------------------------------------------------
    notes = notes_html(ctx.notes) if ctx.notes.strip() else (
        "<p class='empty'>(Interprétation à compléter : observations de terrain, faciès "
        "reconnus, comparaison avec la carte géologique et les sondages.)</p>")
    sections.append(f"<section id='s2'><h2>2. Interprétation du géologue</h2>"
                    f"<div class='notes'>{notes}</div></section>")
    # 3. Données et chaîne -----------------------------------------------------------------
    rows = []
    if reg:
        for role, key in (("Hyperspectral (image à recaler)", "hsi"),
                          ("Multispectral (référence)", "msi")):
            item = reg["inputs"][key]
            rows.append([esc(role), esc(item["sensor"]), esc(item["acquired_at"][:16]
                         .replace("T", " ")) + " UTC", f"<code>{esc(item['scene_id'])}</code>"])
    data_table = _table(["Rôle", "Capteur", "Acquisition", "Scène"], rows, num_from=9) if rows \
        else "<p class='empty'>Métadonnées du recalage indisponibles.</p>"
    gap = (f"<p>Écart d'acquisition : {fr(reg['inputs'].get('time_gap_hours'), 1)} h ; "
           f"fraction claire : {fr(100 * reg['inputs'].get('clear_fraction', 0), 1)} %.</p>"
           if reg else "")
    sections.append(f"<section id='s3' class='major'><h2>3. Données et chaîne de traitement</h2>"
                    f"{data_table}{gap}{_figure(ctx, 'workflow')}</section>")
    # 4. Recalage ---------------------------------------------------------------------------
    if reg:
        s, rm, ho = reg["shift_at_center"], reg["rmse"], reg["holdout"]
        win, sel = reg["windows"], reg["model"]["selection"]
        aa = reg.get("absolute_accuracy") or {}
        metrics = [
            ["Décalage mesuré (centre)", f"{fr(s['east_m'])} m E · {fr(s['north_m'])} m N "
             f"(± {fr(s.get('std_error_m'))} m)"],
            ["Modèle retenu", f"{esc(reg['model']['kind'])} — {esc(sel.get('reason', ''))}"],
            ["Fenêtres fiables / mesurées / total",
             f"{win['reliable']} / {win['measured']} / {win['total']}"],
            ["RMSE des décalages avant → après", f"{fr(rm['before_m'])} → {fr(rm['after_m'])} m"],
            ["Résidu hold-out (à citer)", f"{fr(ho['holdout_residual_m'])} m "
             f"({ho['holdout_windows']} fenêtres de contrôle)"],
            ["Précision absolue indicative", f"≈ {fr(aa.get('indicative_m'))} m — "
             f"{esc(aa.get('note', ''))}"],
            ["Grille commune", f"{reg['grid']['rows']} × {reg['grid']['cols']} px à "
             f"{fr(reg['grid']['resolution_m'], 0)} m"],
        ]
        sections.append(
            "<section id='s4'><h2>4. Recalage géométrique EMIT → Sentinel-2</h2>"
            + _table(["Indicateur", "Valeur"], metrics, num_from=9,
                     caption=f"Convention : {reg.get('convention', '')}")
            + _figure(ctx, "registration") + "</section>")
    # 5. Carte -------------------------------------------------------------------------------
    total = window_area_ha(seg)
    class_rows = [[
        _dot(c["color"]) + esc(c["name"]), f"{c['seeds_used']} / {c['seeds_given']}",
        fr(c["final_area_ha"], 1), fr(100 * c["final_area_ha"] / total if total else 0, 1),
        str(c["polygons"]), fr(c["mean_sam_deg"], 2)] for c in seg["classes"]]
    w = seg["window"]
    sections.append(
        "<section id='s5' class='major'><h2>5. Carte lithologique</h2>"
        + _figure(ctx, "map")
        + _table(["Classe", "Graines utilisées / données", "Surface (ha)", "Part de la zone (%)",
                  "Polygones", "SAM moyen (°)"], class_rows,
                 caption=f"Zone traitée : {w['width']} × {w['height']} px à "
                         f"{fr(w['resolution_m'], 0)} m ({fr(total, 0)} ha). Unité minimale "
                         f"cartographiée : {fr(seg['params']['min_area_ha'], 1)} ha.")
        + _figure(ctx, "surfaces") + "</section>")
    # 6. Spectres ----------------------------------------------------------------------------
    keys = [k for k in FEATURES if any(k in d for d in ctx.depths.values())]
    depth_rows = [[_dot(seg_color(seg, n)) + esc(n)]
                  + [f"{fr(d[k][0], 3)} ± {fr(d[k][1], 3)}" if k in d else "—" for k in keys]
                  for n, d in ctx.depths.items()]
    depth_table = _table(["Classe"] + [f"{FEATURES[k].label_fr} {FEATURES[k].center_nm:.0f} nm"
                                       for k in keys], depth_rows,
                         caption="Médiane ± écart absolu médian (MAD) de la profondeur de bande "
                                 "(1 − R/Rc, continuum linéaire entre épaulements, ADR-001), "
                                 "sur les pixels finaux de chaque classe.") if depth_rows else ""
    sections.append("<section id='s6'><h2>6. Signatures spectrales</h2>"
                    + _figure(ctx, "spectra") + _figure(ctx, "band_depths") + depth_table
                    + "<p class='small'>La carbonate-fluorapatite (francolite) n'a pas de bande "
                      "SWIR diagnostique forte : un niveau phosphaté se reconnaît surtout par un "
                      "spectre SWIR plat et le contraste avec les carbonates (CO₃ 2330 nm) et les "
                      "argiles (Al-OH 2205 nm).</p></section>")
    sections.append(_validation_section(ctx))
    # 8. Contrôles qualité ---------------------------------------------------------------------
    qc = [f"<p>Exclusion NDVI &gt; {fr(seg['params']['ndvi_max'], 2)} : "
          f"{seg['excluded']['ndvi_px']:,} px ; pixels sans données HSI : "
          f"{seg['excluded']['nodata_px']:,} px.</p>".replace(",", " ")]
    qc.append(_figure(ctx, "ndvi"))
    if seg["seeds_rejected"]:
        qc.append("<h3>Graines rejetées</h3>" + _table(
            ["Identifiant", "Classe", "Lon, lat (°)", "Motif"],
            [[esc(r.get("id") or "—"), esc(r["class_name"]),
              f"{r['lon']:.5f}, {r['lat']:.5f}", esc(r["reason"])]
             for r in seg["seeds_rejected"]], num_from=9))
    qc.append("<h3>Points de vigilance</h3>" + (
        "<ul>" + "".join(f"<li>{esc(x)}</li>" for x in seg["warnings"]) + "</ul>"
        if seg["warnings"] else "<p class='empty'>Aucun avertissement émis par le traitement."
        "</p>"))
    sections.append("<section id='s8'><h2>8. Contrôles qualité</h2>" + "".join(qc) + "</section>")
    # 9. Limites -------------------------------------------------------------------------------
    lim = list(seg["limitations"]) + (
        [f"Recalage : {x}" for x in (reg or {}).get("limitations", [])])
    lim.append("Seuils provisoires (ADR-003) en attendant la vérité terrain OCP : SAM, NDVI 0,30, "
               "unité minimale 1 ha, critère de réussite OA ≥ 0,85.")
    sections.append("<section id='s9'><h2>9. Limites et statut</h2><ul>"
                    + "".join(f"<li>{esc(x)}</li>" for x in lim) + "</ul></section>")
    # 10. Reproductibilité --------------------------------------------------------------------
    params = [[f"<code>{esc(k)}</code>", f"<code>{esc(v)}</code>"]
              for k, v in seg["params"].items()]
    ids = [["Segmentation", f"<code>{esc(seg['job_id'])}</code>"],
           ["Cube fusionné (recalage)", f"<code>{esc(seg['cube_job_id'])}</code>"]]
    if reg and reg.get("fusion"):
        f = reg["fusion"]
        ids.append(["Tenseur fusionné", f"{f['band_count']} bandes ({f['msi_band_count']} S2 + "
                    f"{f['hsi_band_count']} HSI), {f['width']} × {f['height']} px, "
                    f"{esc(f['crs'])}"])
    files = "".join(f"<li><code>{esc(n)}</code> — {esc(d)}</li>" for n, d in ctx.files)
    sections.append(
        "<section id='s10' class='major'><h2>10. Reproductibilité</h2>"
        + _table(["Élément", "Valeur"], ids, num_from=9)
        + "<h3>Paramètres de segmentation</h3>"
        + _table(["Paramètre", "Valeur"], params, num_from=9)
        + (f"<h3>Contenu du dossier téléchargeable</h3><ul class='small'>{files}</ul>"
           if files else "")
        + f"<p class='small'>{esc(ctx.software)}</p></section>")

    figs = sorted(ctx.figures.values(), key=lambda f: f.number)
    toc = "".join(f"<li><a href='#s{i}'>{i}. {esc(t)}</a></li>" for i, t in enumerate(
        ["Synthèse", "Interprétation du géologue", "Données et chaîne de traitement",
         "Recalage géométrique", "Carte lithologique", "Signatures spectrales",
         "Validation de terrain", "Contrôles qualité", "Limites et statut",
         "Reproductibilité"], 1)
        if reg or i != 4)
    fig_list = "".join(f"<li><a href='#fig-{esc(f.key)}'>Figure {f.number} — {esc(f.title)}"
                       "</a></li>" for f in figs)
    meta = [("Auteur", esc(ctx.author) or "—"), ("Organisme", esc(ctx.organisation) or "—"),
            ("Date", esc(ctx.generated_at)), ("Site", esc(ctx.site)),
            ("Emprise (WGS 84)", f"{b[0]:.4f}° à {b[2]:.4f}° E · {b[1]:.4f}° à {b[3]:.4f}° N")]
    head = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in meta)
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(ctx.title)}</title><style>{CSS}</style></head><body>
<header><h1>{esc(ctx.title)}</h1>
<p class="subtitle">Cartographie lithologique semi-automatique · EMIT (hyperspectral) recalé sur
Sentinel-2 · WebSIG Modules 3 et 4</p>
<table class="meta">{head}</table>
<div class="status"><strong>Statut : document de travail.</strong> Les polygones sont
« compatibles » avec les graines placées par le géologue ; ils ne constituent pas une carte
géologique validée tant qu'ils n'ont pas été confrontés à la vérité terrain (sondages, levés).</div>
<p class="print-hint">Pour un PDF : menu du navigateur → Imprimer → « Enregistrer au format PDF »
(A4, marges par défaut). Les figures haute définition (PNG 300 dpi, SVG) et les données (CSV) sont
dans le dossier ZIP.</p>
<nav><h3>Sommaire</h3><ol class="toc">{toc}</ol><h3>Figures</h3><ul class="toc">{fig_list}</ul>
</nav></header>
<main>{''.join(sections)}</main></body></html>
"""


def _pct(v) -> str:
    return "—" if v is None else f"{fr(100 * v, 1)} %"


def _pct_ci(ci) -> str:
    return "—" if not ci else f"{fr(100 * ci[0], 1)}–{fr(100 * ci[1], 1)} %"


def _validation_section(ctx: ReportContext) -> str:
    val = ctx.validation
    head = "<section id='s7' class='major'><h2>7. Validation de terrain</h2>"
    if not val:
        return (head + "<p class='empty'>Aucune observation de terrain enregistrée. Dans l'outil : "
                "« Validation de terrain » → télécharger le plan d'échantillonnage (CSV ou GPX), "
                "relever la lithologie observée à chaque point, puis importer la fiche remplie. "
                "Les points sont tirés au hasard dans chaque classe, à distance des limites "
                "(incertitude de position) et des graines (indépendance), selon Olofsson et al. "
                "(2014).</p></section>")
    fields = val["field_classes"]
    rows = [[f"<strong>{esc(m)}</strong>"] + [str(val["matrix"][m].get(r, 0)) for r in fields]
            + [str(sum(val["matrix"][m].values()))] for m in val["map_classes"]
            if sum(val["matrix"][m].values())]
    matrix = _table(["Carte ↓ / terrain →"] + [esc(f) for f in fields] + ["Total"], rows,
                    caption="Matrice d'erreur en nombre de points : lignes = classe "
                            "cartographiée, colonnes = lithologie observée sur le terrain.")
    acc = [[esc(n), str(v["map_points"]), _pct(v["users_accuracy"]),
            _pct_ci(v["users_accuracy_ci95"]), _pct(v["producers_accuracy"]),
            fr(v["mapped_area_ha"], 1),
            "—" if v["estimated_area_ha"] is None else
            f"{fr(v['estimated_area_ha'], 1)} ± {fr(v['estimated_area_ci95_ha'], 1)}"]
           for n, v in val["per_class"].items() if v["map_points"] or v["field_points"]]
    accuracy = _table(["Classe", "Points", "Précision utilisateur", "IC 95 %",
                       "Précision producteur", "Surface cartographiée (ha)",
                       "Surface estimée (ha, ± IC 95 %)"], acc,
                      caption="Précision utilisateur = 1 − erreur de commission ; précision "
                              "producteur = 1 − erreur d'omission (pondérée par les surfaces).")
    ci = val.get("overall_accuracy_area_weighted_ci95")
    verdict = ("<strong>atteint</strong>" if val["meets_target"]
               else "<strong>non atteint</strong>")
    summary = (f"<p>{val['n_points']} points observés ({val.get('unvisited_points', 0)} non "
               f"visités), fiche « {esc(val.get('source_file', ''))} ». Précision globale "
               f"pondérée par les surfaces : <strong>{_pct(val['overall_accuracy_area_weighted'])}"
               f"</strong> (IC 95 % : {_pct_ci(ci)}) ; non pondérée : "
               f"{_pct(val['overall_accuracy'])}. Objectif provisoire "
               f"{fr(100 * val['target'], 0)} % (ADR-003) : {verdict}.</p>")
    warn = ("<ul>" + "".join(f"<li>{esc(w)}</li>" for w in val["warnings"]) + "</ul>"
            if val.get("warnings") else "")
    return (head + summary + matrix + accuracy + _figure(ctx, "validation") + warn
            + f"<p class='small'>{esc(val.get('method', ''))}</p></section>")


def seg_color(seg: dict, name: str) -> str:
    return next((c["color"] for c in seg["classes"] if c["name"] == name), "#999999")
