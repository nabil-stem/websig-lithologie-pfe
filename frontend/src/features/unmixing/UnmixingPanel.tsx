// Module 5 « Démélange » tab: HySime → VCA → FCLS on the active cube (fusion or EMIT only),
// pure spectra with their main SWIR absorption and USGS mineral candidates, abundance maps.
import type { Map as MlMap } from "maplibre-gl";
import { useEffect, useMemo, useState } from "react";
import {
  annotationApi,
  api,
  m5Api,
  type UnmixingEndmember,
  type UnmixingParams,
  type UnmixingReport,
} from "../../api/client";
import { JobProgress } from "../processing/JobProgress";
import { SpectralChart, type SpectrumSeries } from "../processing/SpectralChart";
import { useJob } from "../processing/useJob";
import { isPrimary, useKeydown } from "../../shortcuts";

const LAST_KEY = "websig.lastUnmixing";
const LAYER = "m5-abundance";
const COLORS = ["#e8b03a", "#6fa8dc", "#93c47d", "#c27ba0", "#e06666", "#76a5af", "#f6b26b", "#8e7cc3",
  "#b6d7a8", "#a4c2f4", "#ffd966", "#d5a6bd", "#999999", "#45818e", "#bf9000", "#674ea7",
  "#38761d", "#cc0000", "#0b5394", "#7f6000"];
const DEFAULTS: UnmixingParams = {
  n_endmembers: null, max_endmembers: 8, spectral_range: "full", mineral_context: "all",
};
const CONFIDENCE_HINT: Record<UnmixingEndmember["confidence"], string> = {
  forte: "absorption SWIR marquée (≥ 10 %) et forme proche (≤ 3°) d'un spectre USGS",
  moyenne: "absorption nette (≥ 5 %), forme compatible (≤ 6°)",
  faible: "absorption faible ou absente : seul le spectre entier est comparé",
};

type Shown = { kind: "em"; index: number } | { kind: "rgb" } | { kind: "rmse" } | null;

function useAbundanceLayer(map: MlMap | null, jobId: string | null, shown: Shown, visible: boolean) {
  useEffect(() => {
    if (!map) return;
    const clear = () => {
      if (map.getLayer(LAYER)) map.removeLayer(LAYER);
      if (map.getSource(LAYER)) map.removeSource(LAYER);
    };
    clear();
    if (!jobId || !shown || !visible) return clear;
    const [name, bands] = shown.kind === "rmse" ? ["rmse.tif", "1"]
      : shown.kind === "rgb" ? ["abundances.tif", "1,2,3"] : ["abundances.tif", String(shown.index)];
    map.addSource(LAYER, { type: "raster", tiles: [api.tileUrl(jobId, name, bands)], tileSize: 256 });
    map.addLayer({ id: LAYER, type: "raster", source: LAYER, paint: { "raster-opacity": 0.85 } },
      map.getLayer("aoi-line") ? "aoi-line" : undefined);
    return clear;
  }, [map, jobId, shown, visible]);
}

export function UnmixingPanel({ map, cubeJobId, active }: {
  map: MlMap | null; cubeJobId: string | null; active: boolean;
}) {
  const [params, setParams] = useState<UnmixingParams>(DEFAULTS);
  const [jobId, setJobId] = useState<string | null>(null);
  const [report, setReport] = useState<UnmixingReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<Shown>(null);
  const { status, error: pollError } = useJob(jobId);
  const running = status?.state === "queued" || status?.state === "running";

  // Restore the last unmixing of the active cube (survives a page reload).
  useEffect(() => {
    setReport(null);
    setShown(null);
    const saved = JSON.parse(localStorage.getItem(LAST_KEY) ?? "null") as { cube: string; job: string } | null;
    if (cubeJobId && saved?.cube === cubeJobId) {
      m5Api.unmixingReport(saved.job).then((r) => { setReport(r); setJobId(null); setShown({ kind: "em", index: 1 }); })
        .catch(() => localStorage.removeItem(LAST_KEY));
    }
  }, [cubeJobId]);

  useEffect(() => {
    if (!jobId || status?.job_id !== jobId) return;
    if (status.state === "succeeded" && cubeJobId) {
      m5Api.unmixingReport(jobId)
        .then((r) => {
          setReport(r);
          setShown({ kind: "em", index: 1 });
          localStorage.setItem(LAST_KEY, JSON.stringify({ cube: cubeJobId, job: jobId }));
        })
        .catch((e: Error) => setError(e.message));
    } else if (status.state === "failed") {
      setError(status.error ?? "Le démélange a échoué");
    }
  }, [jobId, status?.state]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    if (!cubeJobId || running) return;
    setError(null);
    setReport(null);
    setShown(null);
    try {
      setJobId((await m5Api.startUnmixing(cubeJobId, params)).job_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  useKeydown((e) => {
    if (isPrimary(e) && e.key === "Enter") { void start(); return true; }
  }, active);

  const resultJob = report?.job_id ?? null;
  useAbundanceLayer(map, resultJob, shown, active);

  const series = useMemo<SpectrumSeries[]>(() => (report?.endmembers ?? []).map((m, i) => ({
    name: m.title, wavelengthsNm: report!.wavelengths_nm, reflectance: m.spectrum,
    color: COLORS[i % COLORS.length], mode: "lines" as const,
  })), [report]);

  return (
    <section className="panel">
      <h2>Démélange spectral{__DEV_INFO__ && " (M5)"}</h2>
      {__DEV_INFO__ && <p className="muted small">
        Chaque pixel est décomposé en un mélange de quelques matériaux purs : HySime estime leur nombre,
        VCA extrait leurs spectres, FCLS calcule leurs proportions (positives, somme égale à 1). Chaque spectre
        est ensuite lu par son absorption principale et comparé à la bibliothèque minérale USGS.
      </p>}
      {!cubeJobId && (
        <p className="annotation-warning">
          Préparez d'abord un cube dans l'onglet Recalage : fusion EMIT + Sentinel-2, ou EMIT seul.
        </p>
      )}

      <fieldset className="data-fieldset" disabled={running || !cubeJobId}>
        <legend className="visually-hidden">Paramètres du démélange</legend>
        <div className="grid2">
          <label className="field">
            Domaine spectral
            <select value={params.spectral_range}
              onChange={(e) => setParams({ ...params, spectral_range: e.target.value as UnmixingParams["spectral_range"] })}>
              <option value="full">Complet (420–2450 nm)</option>
              <option value="swir">SWIR (2000–2450 nm) : argiles, carbonates</option>
            </select>
          </label>
          <label className="field">
            Nombre de matériaux
            <select value={params.n_endmembers ?? "auto"}
              onChange={(e) => setParams({ ...params, n_endmembers: e.target.value === "auto" ? null : Number(e.target.value) })}>
              <option value="auto">Automatique (HySime, {params.max_endmembers} au plus)</option>
              {Array.from({ length: 11 }, (_, i) => i + 2).map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
        </div>
        <label className="field">
          Minéraux candidats
          <select value={params.mineral_context}
            onChange={(e) => setParams({ ...params, mineral_context: e.target.value as UnmixingParams["mineral_context"] })}>
            <option value="all">Toute la bibliothèque USGS (577 spectres)</option>
            <option value="sedimentary">Bassins sédimentaires : carbonates, argiles, évaporites, apatites, oxydes de fer</option>
          </select>
        </label>
      </fieldset>
      <button className="btn" onClick={() => void start()} disabled={!cubeJobId || running}
        aria-keyshortcuts="Control+Enter" title="Ctrl+Entrée">
        {running ? "Démélange en cours…" : "Lancer le démélange"}
      </button>
      {error && <p className="error" role="alert">{error}</p>}
      {pollError && <p className="error" role="alert">Suivi interrompu : {pollError}</p>}
      {status && jobId && status.job_id === jobId && running && (
        <JobProgress status={status} onCancel={() => void api.cancelJob(jobId)} />
      )}

      {report && (
        <div className="report">
          <h3>{report.n_endmembers} matériaux · {report.bands_used} bandes ({report.range_nm[0]}–{report.range_nm[1]} nm)</h3>
          <p className="muted small">
            Nombre : {report.n_endmembers_source}. Candidats : {report.mineral_context === "sedimentary"
              ? "minéraux des bassins sédimentaires" : "toute la bibliothèque"} ({report.library_size} spectres). Grille {report.processing.width} × {report.processing.height} px à{" "}
            {report.processing.resolution_m} m. Erreur de reconstruction : médiane {report.rmse.median?.toFixed(4)},
            95 % sous {report.rmse.p95?.toFixed(4)} (réflectance).
          </p>
          <SpectralChart series={series} height={260} showLegend={false} uiRevision={`m5-${report.job_id}`}
            xRange={report.spectral_range === "swir" ? [1990, 2460] : [380, 2500]} />

          <div className="data-row" role="radiogroup" aria-label="Carte affichée">
            <span className="muted small">Carte :</span>
            {report.n_endmembers >= 3 && (
              <label className="field check">
                <input type="radio" name="m5-map" checked={shown?.kind === "rgb"} onChange={() => setShown({ kind: "rgb" })} />
                EM1 / EM2 / EM3 en rouge / vert / bleu
              </label>
            )}
            <label className="field check">
              <input type="radio" name="m5-map" checked={shown?.kind === "rmse"} onChange={() => setShown({ kind: "rmse" })} />
              Erreur de reconstruction
            </label>
            <label className="field check">
              <input type="radio" name="m5-map" checked={shown === null} onChange={() => setShown(null)} />
              Aucune
            </label>
          </div>

          <div className="annotation-table-wrap"><table className="annotation-table m5-table">
            <thead>
              <tr><th>Carte</th><th>Matériau</th><th>Absorption</th><th>Candidats USGS</th><th>Part</th></tr>
            </thead>
            <tbody>
              {report.endmembers.map((m, i) => (
                <tr key={m.index}>
                  <td>
                    <input type="radio" name="m5-map" aria-label={`Afficher l'abondance de ${m.label}`}
                      checked={shown?.kind === "em" && shown.index === m.index}
                      onChange={() => setShown({ kind: "em", index: m.index })} />
                  </td>
                  <td>
                    <span className="m5-swatch" style={{ background: COLORS[i % COLORS.length] }} aria-hidden="true" />
                    <strong>{m.label}</strong>
                    <div className="small" title={CONFIDENCE_HINT[m.confidence]}>confiance {m.confidence}</div>
                  </td>
                  <td>
                    {m.absorption && m.diagnostic
                      ? <>{m.absorption.family} <span className="muted small">{m.absorption.position_nm.toFixed(0)} nm, {(100 * m.absorption.depth).toFixed(0)} %</span>
                          <div className="muted small">{m.absorption.family_hint}</div></>
                      : <span className="muted small">pas d'absorption SWIR nette</span>}
                  </td>
                  <td className="small">
                    {m.candidates.map((c) => (
                      <div key={c.name}>{c.name} <span className="muted">({(m.diagnostic ? c.swir_cr_sam_deg : c.sam_deg)?.toFixed(1)}°)</span></div>
                    ))}
                  </td>
                  <td>{(100 * m.mean_abundance).toFixed(0)} %</td>
                </tr>
              ))}
            </tbody>
          </table></div>
          <p className="muted small">Gris : 0 (noir) à la proportion maximale (blanc) du matériau choisi.</p>
          <ul className="small">
            {report.limitations.map((l) => <li key={l}>{l}</li>)}
          </ul>
          <p className="small">
            Télécharger :{" "}
            <a href={annotationApi.fileUrl(report.job_id, report.files.abundances)}>abondances (GeoTIFF)</a> ·{" "}
            <a href={annotationApi.fileUrl(report.job_id, report.files.rmse)}>erreur (GeoTIFF)</a> ·{" "}
            <a href={annotationApi.fileUrl(report.job_id, report.files.endmembers)}>spectres et candidats (JSON)</a>
          </p>
        </div>
      )}
    </section>
  );
}
