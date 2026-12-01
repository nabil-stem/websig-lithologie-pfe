import type { Map as MlMap } from "maplibre-gl";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { annotationApi, api, isFinal, type JobStatus, type Seed, type SegmentationGeoJson, type SegmentationPresets, type SegmentationReport, type ValidationPlan } from "../../api/client";
import type { MapClick } from "../../map/MapCanvas";
import { JobProgress } from "../processing/JobProgress";
import { SpectralInspector } from "../processing/SpectralInspector";
import { useJob } from "../processing/useJob";
import { annotationError, classColor, readableDetail } from "./annotationUtils";
import { SeedCsvImport } from "./SeedCsvImport";
import { useSeedLayer } from "./SeedLayer";
import { SeedTable } from "./SeedTable";
import { DEFAULT_PARAMS, SegmentationForm } from "./SegmentationForm";
import { useSegmentationLayer } from "./SegmentationLayer";
import { SegmentationResult } from "./SegmentationResult";
import { useValidationPlanLayer } from "./FieldValidation";
import { useSeeds } from "./useSeeds";
import { digitOf, isPrimary, useKeydown } from "../../shortcuts";

const NO_LITHOLOGIES: SegmentationPresets["lithologies"] = [];

/** Remounting this monitor retries polling without submitting a second job. */
function SegmentationJob({ jobId, onStatus, onCancel, onRetry }: {
  jobId: string; onStatus: (status: JobStatus) => void; onCancel: () => void; onRetry: () => void;
}) {
  const { status, error } = useJob(jobId);
  useEffect(() => { if (status?.job_id === jobId) onStatus(status); }, [jobId, status, onStatus]);
  return <>
    {status?.job_id === jobId && <JobProgress status={{ ...status,
      error: status.error ? readableDetail(status.error, "La propagation a échoué. Vérifiez les graines et les paramètres.") : null,
      message: status.state === "succeeded" ? "Propagation terminée — résultats ci-dessous."
        : status.state === "cancelled" ? "Propagation annulée."
        : readableDetail(status.message, "Traitement en cours…"),
      step: "Propagation",
    }} onCancel={onCancel} />}
    {!status && !error && <p className="muted small" role="status">Suivi de la tâche en cours de connexion…</p>}
    {error && <div className="annotation-warning" role="alert">
      <p>Suivi interrompu : vérifiez la connexion. La tâche peut continuer sur le serveur.</p>
      <div className="annotation-actions">
        <button type="button" className="btn btn--ghost" onClick={onRetry}>Réessayer le suivi</button>
        <button type="button" className="btn btn--ghost" onClick={onCancel}>Annuler la tâche</button>
      </div>
    </div>}
  </>;
}

export function AnnotationPanel({ map, lastClick, cubeJobId, active }: {
  map: MlMap | null; lastClick: MapClick | null; cubeJobId: string | null; active: boolean;
}) {
  const { seeds, append, remove, clear, storageError } = useSeeds();
  const [mode, setMode] = useState<"inspect" | "seed">("inspect");
  const [inspectClick, setInspectClick] = useState<MapClick | null>(null);
  const handledClick = useRef<MapClick | null>(null);
  const [presets, setPresets] = useState<SegmentationPresets | null>(null);
  const [presetError, setPresetError] = useState<string | null>(null);
  const [presetAttempt, setPresetAttempt] = useState(0);
  const [activeClass, setActiveClass] = useState("Phosphate");
  const [customClasses, setCustomClasses] = useState<string[]>([]);
  const [customOpen, setCustomOpen] = useState(false);
  const [customName, setCustomName] = useState("");
  const [params, setParams] = useState(DEFAULT_PARAMS);
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobCube, setJobCube] = useState<string | null>(null);
  const [jobStatus, setJobStatus] = useState<JobStatus | null>(null);
  const [monitorAttempt, setMonitorAttempt] = useState(0);
  const [resultAttempt, setResultAttempt] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [resultError, setResultError] = useState<string | null>(null);
  const [report, setReport] = useState<SegmentationReport | null>(null);
  const [geojson, setGeojson] = useState<SegmentationGeoJson | null>(null);
  const [opacity, setOpacity] = useState(0.45);
  const [validationPlan, setValidationPlan] = useState<ValidationPlan | null>(null);
  const counts = useMemo(() => {
    const result = new Map<string, number>();
    for (const seed of seeds) result.set(seed.class_name, (result.get(seed.class_name) ?? 0) + 1);
    return result;
  }, [seeds]);
  const lithologies = presets?.lithologies ?? NO_LITHOLOGIES;
  const classes = useMemo(() => [...new Set([...lithologies.map((p) => p.name), ...customClasses, ...counts.keys()])], [lithologies, customClasses, counts]);
  const running = submitting || !!jobId && (!jobStatus || jobStatus.job_id !== jobId || !isFinal(jobStatus.state));

  useEffect(() => {
    let alive = true;
    setPresetError(null);
    annotationApi.presets().then((value) => {
      if (!alive) return;
      setPresets(value);
      setActiveClass((name) => value.lithologies.some((p) => p.name === name) ? name : value.lithologies[0]?.name || name);
    }).catch((e: unknown) => {
      if (alive) setPresetError(annotationError(e, "Palette et référentiels indisponibles. Vérifiez la connexion au serveur."));
    });
    return () => { alive = false; };
  }, [presetAttempt]);

  useEffect(() => {
    if (!lastClick || lastClick === handledClick.current) return;
    handledClick.current = lastClick;
    if (!active) return;
    if (mode === "inspect") setInspectClick(lastClick);
    else if (activeClass.trim()) append([{ ...lastClick, class_name: activeClass, source: "click", id: crypto.randomUUID() }]);
  }, [lastClick, active, mode, activeClass, append]);

  // A class removed from the seeds cannot leave an invalid Random Walker selection behind.
  useEffect(() => {
    if (counts.size < 2) setParams((current) => current.method === "random_walker" ? { ...current, method: "region_growing" } : current);
  }, [counts.size]);

  const matchingReport = report?.cube_job_id === cubeJobId ? report : null;
  useSeedLayer(map, seeds, lithologies, active && mode === "seed");
  useSegmentationLayer(map, matchingReport ? geojson : null, matchingReport, opacity, active && mode === "inspect");
  useValidationPlanLayer(map, matchingReport ? validationPlan : null);

  const completed = jobStatus?.job_id === jobId && jobStatus.state === "succeeded";
  useEffect(() => {
    if (!completed || !jobId) return;
    let alive = true;
    setResultError(null);
    Promise.all([annotationApi.report(jobId), annotationApi.geojson(jobId)]).then(([nextReport, nextGeojson]) => {
      if (!alive) return;
      setReport(nextReport);
      setGeojson(nextGeojson);
    }).catch((e: unknown) => {
      if (alive) setResultError(annotationError(e, "Le traitement est terminé, mais le résultat est indisponible. Réessayez son chargement."));
    });
    return () => { alive = false; };
  }, [completed, jobId, resultAttempt]);

  const start = async () => {
    if (!cubeJobId || !seeds.length || running || submittingRef.current) return;
    if (params.method === "random_walker" && counts.size < 2) {
      setError("Random Walker nécessite au moins deux classes avec des graines.");
      return;
    }
    submittingRef.current = true;
    setSubmitting(true);
    setError(null);
    setResultError(null);
    try {
      const accepted = await annotationApi.start(cubeJobId, seeds, params);
      setJobCube(cubeJobId);
      setJobStatus(null);
      setReport(null);
      setGeojson(null);
      setJobId(accepted.job_id);
    } catch (e) {
      setError(annotationError(e, "Impossible de lancer la propagation. Vérifiez la connexion au serveur."));
    } finally { submittingRef.current = false; setSubmitting(false); }
  };
  const cancel = async () => {
    if (!jobId) return;
    setError(null);
    try { await api.cancelJob(jobId); setMonitorAttempt((v) => v + 1); }
    catch (e) { setError(annotationError(e, "Annulation impossible. Vérifiez la connexion et réessayez.")); }
  };
  const receiveStatus = useCallback((status: JobStatus) => setJobStatus(status), []);
  // I / G: click mode · 1–9: active class · Ctrl+Z: remove the last seed · Ctrl+Entrée: propagate.
  useKeydown((e) => {
    if (isPrimary(e) && e.key === "Enter") { void start(); return true; }
    if (isPrimary(e) && !e.shiftKey && e.key.toLowerCase() === "z") {
      if (!seeds.length) return;
      remove(seeds.length - 1);
      return true;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const letter = e.key.toLowerCase();
    if (letter === "i" || letter === "g") { setMode(letter === "i" ? "inspect" : "seed"); return true; }
    const digit = digitOf(e);
    if (digit !== null && classes[digit - 1]) { setActiveClass(classes[digit - 1]); return true; }
  }, active);
  const appendCsv = (newSeeds: Seed[]) => {
    append(newSeeds);
    if (newSeeds[0]) setActiveClass(newSeeds[0].class_name);
  };

  return (
    <section className="panel annotation" aria-label="Annotation lithologique">
      <div className="annotation-actions" role="group" aria-label="Mode de clic sur la carte">
        <button type="button" className={`btn ${mode === "inspect" ? "" : "btn--ghost"}`} aria-pressed={mode === "inspect"} aria-keyshortcuts="I" onClick={() => setMode("inspect")}>Inspecter <kbd aria-hidden="true">I</kbd></button>
        <button type="button" className={`btn ${mode === "seed" ? "" : "btn--ghost"}`} aria-pressed={mode === "seed"} aria-keyshortcuts="G" onClick={() => setMode("seed")}>Placer des graines <kbd aria-hidden="true">G</kbd></button>
      </div>
      <h2>Annotation lithologique</h2>
      <p className="muted small">{mode === "seed" ? `Cliquez sur la carte pour ajouter une graine de la classe « ${activeClass} ».` : "Cliquez sur la carte pour comparer les profils spectraux."}</p>
      {active && mode === "inspect" && <div>
        <h3>Inspecteur spectral</h3>
        <SpectralInspector cubeJobId={cubeJobId} click={inspectClick} />
        <p className="legend muted">Tirets : creux d'absorption diagnostiques (Fe³⁺, Al-OH, Si-OH, CO₃) ; pointillés : indice faible carbonate-fluorapatite ; bandes grisées : absorption atmosphérique (inutilisables).</p>
      </div>}
      <h3>Classes lithologiques</h3>
      {presetError && <div className="annotation-warning" role="alert"><p>{presetError}</p>
        <button type="button" className="btn btn--ghost" onClick={() => setPresetAttempt((v) => v + 1)}>Recharger la palette</button>
      </div>}
      <div className="annotation-palette" role="group" aria-label="Classe active">
        {classes.map((name, index) => <button type="button" key={name} aria-pressed={activeClass === name}
          aria-keyshortcuts={index < 9 ? String(index + 1) : undefined}
          className={`annotation-chip ${activeClass === name ? "annotation-chip--active" : ""}`}
          title={lithologies.find((p) => p.name === name)?.hint || "Classe personnalisée"} onClick={() => setActiveClass(name)}>
          {index < 9 && <kbd className="annotation-key" aria-hidden="true">{index + 1}</kbd>}
          <span className="annotation-dot" style={{ backgroundColor: classColor(name, lithologies) }} />{name}
          <span className={(counts.get(name) ?? 0) < 5 ? "annotation-low" : ""}> ({counts.get(name) ?? 0})</span>
        </button>)}
        <button type="button" className="btn btn--ghost" aria-expanded={customOpen} onClick={() => setCustomOpen((v) => !v)}>Autre classe…</button>
      </div>
      {customOpen && <form className="annotation-actions" onSubmit={(e) => {
        e.preventDefault();
        const name = customName.trim();
        if (!name) return;
        setCustomClasses((current) => [...new Set([...current, name])]);
        setActiveClass(name); setCustomName(""); setCustomOpen(false);
      }}>
        <label className="field">Nom de la classe<input type="text" value={customName} required maxLength={60} onChange={(e) => setCustomName(e.target.value)} /></label>
        <button type="submit" className="btn" disabled={!customName.trim()}>Créer la classe</button>
      </form>}
      <p className="muted small">≥ 5 graines par classe recommandées. Les effectifs inférieurs à 5 sont en orange.</p>
      {storageError && <p className="annotation-warning" role="alert">{storageError}</p>}
      <SeedTable seeds={seeds} onRemove={remove} onClear={clear} />
      <SeedCsvImport presets={presets} classes={classes} activeClass={activeClass} onAppend={appendCsv} />
      {!cubeJobId && <p className="annotation-warning">Lancez d'abord un recalage avec export COG dans l'onglet Recalage.</p>}
      <SegmentationForm params={params} onChange={setParams} classCount={counts.size} disabled={!cubeJobId || !seeds.length}
        running={running} onStart={() => void start()} />
      {error && <p className="error" role="alert">{error}</p>}
      {jobId && <SegmentationJob key={`${jobId}-${monitorAttempt}`} jobId={jobId} onStatus={receiveStatus}
        onCancel={() => void cancel()} onRetry={() => setMonitorAttempt((v) => v + 1)} />}
      {jobCube && jobCube !== cubeJobId && <p className="annotation-warning">La dernière propagation concerne un autre cube. Lancez un nouveau calcul pour le cube affiché.</p>}
      {completed && !report && !resultError && <p className="muted small" role="status">Chargement des polygones et du rapport…</p>}
      {resultError && <div role="alert" className="annotation-warning"><p>{resultError}</p>
        <button type="button" className="btn btn--ghost" onClick={() => setResultAttempt((v) => v + 1)}>Recharger le résultat</button>
      </div>}
      {matchingReport && <SegmentationResult report={matchingReport} opacity={opacity} onOpacity={setOpacity} onValidationPlan={setValidationPlan} />}
    </section>
  );
}
