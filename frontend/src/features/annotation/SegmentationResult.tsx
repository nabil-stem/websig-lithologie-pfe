import { annotationApi, type SegmentationReport, type ValidationPlan } from "../../api/client";
import { formatNumber as n, readableDetail } from "./annotationUtils";
import { FieldValidation } from "./FieldValidation";
import { GeologistReport } from "./GeologistReport";

const DOWNLOADS: [keyof SegmentationReport["files"], string][] = [
  ["geojson", "GeoJSON"], ["gpkg", "GeoPackage"], ["shp", "Shapefile (.zip)"],
  ["mask", "Masque GeoTIFF"], ["seeds", "Graines (CSV)"], ["report", "Rapport JSON"],
];

export function SegmentationResult({ report, opacity, onOpacity, onValidationPlan }: {
  report: SegmentationReport; opacity: number; onOpacity: (opacity: number) => void;
  onValidationPlan: (plan: ValidationPlan | null) => void;
}) {
  const totals = report.classes.reduce((sum, c) => ({ used: sum.used + c.seeds_used, given: sum.given + c.seeds_given,
    propagated: sum.propagated + c.propagated_px, absorption: sum.absorption + c.after_absorption_px,
    final: sum.final + c.final_px, area: sum.area + c.final_area_ha, polygons: sum.polygons + c.polygons }),
  { used: 0, given: 0, propagated: 0, absorption: 0, final: 0, area: 0, polygons: 0 });
  return (
    <section className="report annotation-stack" aria-label="Résultat de propagation">
      <h3>Résultat de propagation</h3>
      <p className="muted small">Zones compatibles avec les graines, à vérifier sur le terrain.</p>
      {report.warnings.length > 0 && <div className="annotation-warning" role="status">
        <strong>Points de vigilance</strong>
        <ul>{report.warnings.map((warning, i) => <li key={i}>{readableDetail(warning, "Vérifiez les paramètres et la couverture des graines.")}</li>)}</ul>
      </div>}
      <label className="field">Opacité des polygones : {Math.round(opacity * 100)} %
        <input type="range" min={0} max={1} step={0.05} value={opacity} onChange={(e) => onOpacity(Number(e.target.value))} />
      </label>
      <dl className="kv">
        <dt>Méthode</dt><dd>{report.method.method === "random_walker" ? "Random Walker"
          : report.method.method === "svm" ? "Classification SVM" : "Croissance de région"}</dd>
        {report.svm && (
          <><dt>Exactitude estimée</dt><dd>
            {report.svm.cv
              ? <>{Math.round(report.svm.cv.oa * 100)} % des exemples bien classés (κ {report.svm.cv.kappa.toFixed(2).replace(".", ",")}),
                  validation croisée en {report.svm.cv.folds} groupes de graines entières
                  <span className="muted"> · mesurée près des graines : la carte entière se vérifie sur le terrain</span></>
              : <span className="muted">non estimée (au moins 2 graines par classe nécessaires)</span>}
          </dd>
          <dt>Exemples</dt><dd>{Object.entries(report.svm.examples).map(([k, v]) => `${k} : ${v} (${report.svm!.seeds[k]} graines)`).join(" · ")}</dd></>
        )}
        <dt>Similarité</dt><dd>{report.method.metric === "sam" ? "SAM" : "Distance pondérée"} · {report.method.threshold_label}</dd>
        <dt>Fenêtre</dt><dd>{n(report.window.width)} × {n(report.window.height)} px · {n(report.window.resolution_m, 1)} m/px</dd>
        <dt>Bandes HSI</dt><dd>{report.window.hsi_bands_used} · {report.window.spectral_range === "swir" ? "SWIR" : "VNIR + SWIR"}</dd>
        <dt>Exclusions</dt><dd>NDVI : {n(report.excluded.ndvi_px)} px · sans données : {n(report.excluded.nodata_px)} px</dd>
        {report.excluded.ndvi_fraction_by_threshold && (
          <><dt>Sensibilité NDVI</dt><dd>
            {Object.entries(report.excluded.ndvi_fraction_by_threshold)
              .map(([t, f]) => `${t.replace(".", ",")} → ${(f * 100).toFixed(1).replace(".", ",")} %`).join(" · ")}
            <span className="muted"> de la zone exclue selon le seuil</span>
          </dd></>
        )}
      </dl>
      <div className="annotation-table-wrap" tabIndex={0} role="region" aria-label="Résultats par classe">
        <table className="annotation-table">
          <caption className="muted small">Bilan par classe · graines utilisées / données · pixels propagés → après SWIR → finaux</caption>
          <thead><tr><th scope="col">Classe</th><th scope="col">Graines</th><th scope="col">Pixels</th><th scope="col">Surface (ha)</th><th scope="col">Polygones</th><th scope="col">SAM moyen (°)</th></tr></thead>
          <tbody>{report.classes.map((c) => <tr key={c.code}>
            <th scope="row"><span className="annotation-dot" style={{ backgroundColor: c.color }} />{c.name}</th>
            <td>{n(c.seeds_used)} / {n(c.seeds_given)}</td><td>{n(c.propagated_px)} → {n(c.after_absorption_px)} → {n(c.final_px)}</td>
            <td>{n(c.final_area_ha, 2)}</td><td>{n(c.polygons)}</td><td>{c.mean_sam_deg == null ? "—" : n(c.mean_sam_deg, 2)}</td>
          </tr>)}</tbody>
          <tfoot><tr><th scope="row">Total</th><td>{n(totals.used)} / {n(totals.given)}</td>
            <td>{n(totals.propagated)} → {n(totals.absorption)} → {n(totals.final)}</td><td>{n(totals.area, 2)}</td><td>{n(totals.polygons)}</td><td>—</td></tr></tfoot>
        </table>
      </div>
      {report.classes.every((c) => c.final_px === 0) && <p className="annotation-warning">Aucun polygone retenu. Revoyez les graines, les filtres et la surface minimale.</p>}
      {report.seeds_rejected.length > 0 && <details>
        <summary>Graines rejetées ({report.seeds_rejected.length})</summary>
        <ul className="small">{report.seeds_rejected.map((s, i) => <li key={i}>
          {s.id || "Sans identifiant"} · {s.class_name} · {s.lon.toFixed(5)}, {s.lat.toFixed(5)}° : {readableDetail(s.reason, "Graine inutilisable dans cette fenêtre.")}
        </li>)}</ul>
      </details>}
      <details><summary>Limites de l'interprétation</summary>
        <p className="muted small">Le rééchantillonnage HSI à 10 m ne crée pas de détail à 10 m. « Compatible phosphate » ne remplace pas une validation géologique.</p>
        <ul className="muted small">{report.limitations.map((text, i) => <li key={i}>{readableDetail(__DEV_INFO__ ? text : text.replace(/ \(ADR-\d+\)/g, ""), "Validez l’interprétation sur le terrain.")}</li>)}</ul>
      </details>
      <h3>Téléchargements SIG</h3>
      <ul className="files">{DOWNLOADS.map(([key, label]) => <li key={key}>
        <a href={annotationApi.fileUrl(report.job_id, report.files[key])} download>{label}</a>
      </li>)}</ul>
      <FieldValidation segmentationJobId={report.job_id} onPlan={onValidationPlan} />
      <GeologistReport segmentationJobId={report.job_id} />
    </section>
  );
}
