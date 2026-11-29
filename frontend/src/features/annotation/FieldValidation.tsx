import { useEffect, useState } from "react";
import { Popup, type GeoJSONSource, type Map as MlMap, type MapLayerMouseEvent } from "maplibre-gl";
import {
  ApiError, annotationApi, type ValidationDesign, type ValidationPlan, type ValidationResult,
} from "../../api/client";
import { formatNumber as n } from "./annotationUtils";

const PLAN_LAYER = "validation-plan";
const DEFAULT_DESIGN: ValidationDesign = {
  per_class: 10, min_distance_m: 120, boundary_buffer_m: 30, include_unclassified: true, seed: 1,
};
const pct = (v: number | null | undefined, digits = 1) => v == null ? "—" : `${n(100 * v, digits)} %`;
const ci = (v: [number, number] | null | undefined) => v ? `${n(100 * v[0], 0)}–${n(100 * v[1], 0)} %` : "—";

/** Validation plan points on the map (white circles with the point id). */
export function useValidationPlanLayer(map: MlMap | null, plan: ValidationPlan | null) {
  useEffect(() => {
    if (!map) return;
    map.addSource(PLAN_LAYER, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    map.addLayer({ id: PLAN_LAYER, type: "circle", source: PLAN_LAYER, paint: {
      "circle-radius": 6, "circle-color": "#ffffff", "circle-stroke-color": "#111111", "circle-stroke-width": 2 } });
    map.addLayer({ id: `${PLAN_LAYER}-label`, type: "symbol", source: PLAN_LAYER, minzoom: 13,
      layout: { "text-field": ["get", "id"], "text-size": 11, "text-offset": [0, 1.2], "text-anchor": "top" },
      paint: { "text-color": "#ffffff", "text-halo-color": "#000000", "text-halo-width": 1.2 } });
    const popup = new Popup();
    const click = (event: MapLayerMouseEvent) => {
      const props = event.features?.[0]?.properties;
      if (props) popup.setLngLat(event.lngLat).setText(`${props.id} · classe cartographiée : ${props.stratum}`).addTo(map);
    };
    map.on("click", PLAN_LAYER, click);
    return () => {
      map.off("click", PLAN_LAYER, click);
      popup.remove();
      for (const id of [`${PLAN_LAYER}-label`, PLAN_LAYER]) if (map.getLayer(id)) map.removeLayer(id);
      if (map.getSource(PLAN_LAYER)) map.removeSource(PLAN_LAYER);
    };
  }, [map]);
  useEffect(() => {
    if (map) (map.getSource(PLAN_LAYER) as GeoJSONSource | undefined)?.setData(plan ?? { type: "FeatureCollection", features: [] });
  }, [map, plan]);
}

export function FieldValidation({ segmentationJobId, onPlan }: {
  segmentationJobId: string; onPlan: (plan: ValidationPlan | null) => void;
}) {
  const [design, setDesign] = useState<ValidationDesign>(DEFAULT_DESIGN);
  const [plan, setPlan] = useState<ValidationPlan | null>(null);
  const [result, setResult] = useState<ValidationResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let stale = false;
    setPlan(null); setResult(null); setError(null); onPlan(null);
    annotationApi.validation(segmentationJobId)
      .then((saved) => { if (!stale) setResult(saved); })
      .catch((e) => { if (!stale && !(e instanceof ApiError && e.status === 404)) setError(String(e)); });
    return () => { stale = true; };
  }, [segmentationJobId, onPlan]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true); setError(null);
    try { await action(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const preparePlan = () => run(async () => {
    const p = await annotationApi.validationPlan(segmentationJobId, design);
    setPlan(p); onPlan(p);
  });
  const upload = (file: File) => run(async () => setResult(await annotationApi.uploadValidation(segmentationJobId, file)));
  const num = (key: "per_class" | "min_distance_m" | "boundary_buffer_m", min: number, max: number) =>
    (e: { target: { value: string } }) => {
      const v = Number(e.target.value);
      if (Number.isFinite(v)) setDesign((d) => ({ ...d, [key]: Math.min(max, Math.max(min, v)) }));
      setPlan(null); onPlan(null);
    };

  return (
    <section className="annotation-stack" aria-label="Validation de terrain">
      <h3>Validation de terrain</h3>
      <p className="muted small">
        Points tirés au hasard dans chaque classe (et hors polygones), loin des limites et des graines :
        relevez la lithologie observée, puis importez la fiche pour mesurer la précision (Olofsson et al. 2014).
      </p>
      <div className="annotation-actions">
        <label className="field">Points par classe
          <input type="number" min={3} max={100} value={design.per_class} onChange={num("per_class", 3, 100)} disabled={busy} />
        </label>
        <label className="field">Espacement (m)
          <input type="number" min={0} max={5000} step={10} value={design.min_distance_m} onChange={num("min_distance_m", 0, 5000)} disabled={busy} />
        </label>
        <label className="field">Marge aux limites (m)
          <input type="number" min={0} max={500} step={5} value={design.boundary_buffer_m} onChange={num("boundary_buffer_m", 0, 500)} disabled={busy} />
        </label>
      </div>
      <label className="field check">
        <input type="checkbox" checked={design.include_unclassified} disabled={busy}
          onChange={(e) => { setDesign((d) => ({ ...d, include_unclassified: e.target.checked })); setPlan(null); onPlan(null); }} />
        Échantillonner aussi « Non classé » (mesure des omissions)
      </label>
      <button type="button" className="btn btn--ghost" onClick={preparePlan} disabled={busy}>Préparer le plan et l'afficher</button>
      {plan && <div className="report-ready" role="status">
        <strong>{plan.features.length} points</strong> · espacement ≥ {n(plan.design.min_distance_m)} m · marge {n(plan.design.boundary_buffer_m)} m
        <ul className="small">{plan.strata.map((s) => <li key={s.name}>{s.name} : {s.points} point(s) sur {n(s.area_ha, 1)} ha</li>)}</ul>
        {plan.warnings.map((w, i) => <p key={i} className="annotation-warning small">{w}</p>)}
        <ul className="files">
          <li><a href={annotationApi.validationPlanUrl(segmentationJobId, design, "csv")} download>Fiche de terrain (CSV, Excel)</a></li>
          <li><a href={annotationApi.validationPlanUrl(segmentationJobId, design, "gpx")} download>Points GPS (GPX)</a></li>
          <li><a href={annotationApi.validationPlanUrl(segmentationJobId, design, "geojson")} download="plan_validation.geojson">GeoJSON (QGIS)</a></li>
        </ul>
      </div>}
      <label className="field">Importer la fiche remplie (colonne « classe_observee »)
        <input type="file" accept=".csv,text/csv" disabled={busy}
          onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); e.target.value = ""; }} />
      </label>
      {error && <p role="alert" className="annotation-warning">{error}</p>}
      {result && <ValidationSummary result={result} />}
    </section>
  );
}

function ValidationSummary({ result }: { result: ValidationResult }) {
  const verdict = result.meets_target == null ? null : result.meets_target ? "objectif atteint" : "objectif non atteint";
  return (
    <div className="report-ready" role="status" aria-label="Précision mesurée">
      <strong>Précision globale pondérée : {pct(result.overall_accuracy_area_weighted)}</strong>
      <span className="muted small"> (IC 95 % {ci(result.overall_accuracy_area_weighted_ci95)}) · {result.n_points} points
        {verdict && <> · {verdict} ({pct(result.target, 0)})</>}</span>
      <div className="annotation-table-wrap" tabIndex={0} role="region" aria-label="Précisions par classe">
        <table className="annotation-table">
          <thead><tr><th scope="col">Classe</th><th scope="col">Points</th><th scope="col">Utilisateur</th><th scope="col">Producteur</th><th scope="col">Surface estimée (ha)</th></tr></thead>
          <tbody>{Object.entries(result.per_class).filter(([, v]) => v.map_points || v.field_points).map(([name, v]) => <tr key={name}>
            <th scope="row">{name}</th><td>{v.map_points}</td>
            <td>{pct(v.users_accuracy, 0)} <span className="muted">({ci(v.users_accuracy_ci95)})</span></td>
            <td>{pct(v.producers_accuracy, 0)}</td>
            <td>{v.estimated_area_ha == null ? "—" : `${n(v.estimated_area_ha, 1)} ± ${n(v.estimated_area_ci95_ha ?? 0, 1)}`}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <details><summary>Matrice d'erreur (lignes = carte, colonnes = terrain)</summary>
        <div className="annotation-table-wrap"><table className="annotation-table">
          <thead><tr><th scope="col">Carte \ terrain</th>{result.field_classes.map((f) => <th scope="col" key={f}>{f}</th>)}</tr></thead>
          <tbody>{result.map_classes.filter((m) => Object.values(result.matrix[m]).some(Boolean)).map((m) => <tr key={m}>
            <th scope="row">{m}</th>{result.field_classes.map((f) => <td key={f}>{result.matrix[m][f] ?? 0}</td>)}
          </tr>)}</tbody>
        </table></div>
      </details>
      {[...result.warnings, ...result.line_errors.map((e) => `Ligne ${e.line} : ${e.message}`)].map((w, i) =>
        <p key={i} className="annotation-warning small">{w}</p>)}
      <p className="muted small">Fiche « {result.source_file} » · {result.unvisited_points} point(s) non visité(s). Le prochain rapport géologique inclut cette validation.</p>
    </div>
  );
}
