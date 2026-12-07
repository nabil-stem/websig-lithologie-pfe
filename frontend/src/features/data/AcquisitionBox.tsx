import { useEffect, useRef, useState } from "react";
import type { Polygon } from "geojson";
import { api, dataApi, isFinal, type AcquireResult, type Bbox, type CredentialsStatus, type EmitGranule, type S2Item, type ScenePair } from "../../api/client";
import { JobProgress } from "../processing/JobProgress";
import { useJob } from "../processing/useJob";
import { dataError, fmtDate, fmtDateTime, LABEL_PATTERN } from "./dataUtils";

export interface AcquisitionDraft {
  key: string;
  pair: ScenePair;
  bbox: Bbox;
  /** Drawn polygon, sent instead of the bbox for a strict clip. */
  roi: Polygon | null;
  defaultLabel: string;
  emit: EmitGranule | undefined;
  s2: S2Item[];
}

const sceneIds = (result: Record<string, unknown> | null): string[] => {
  const scenes = (result as Partial<AcquireResult> | null)?.scenes;
  return Array.isArray(scenes) ? scenes.filter((s): s is string => typeof s === "string") : [];
};

/** 5. Label + launch of the acquisition/preparation job, with the shared progress bar and cancel. */
export function AcquisitionBox({ draft, credentials, onRunningChange, onSucceeded, onClose }: {
  draft: AcquisitionDraft;
  credentials: CredentialsStatus | null;
  onRunningChange: (running: boolean) => void;
  onSucceeded: (scenes: string[]) => void;
  onClose: () => void;
}) {
  const [label, setLabel] = useState(draft.defaultLabel);
  const [includeEmit, setIncludeEmit] = useState(credentials?.earthdata !== "missing");
  const [method, setMethod] = useState<"median" | "mean">("median");
  const isComposite = draft.pair.s2_dates.length > 1;
  const [jobId, setJobId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { status, error: pollError } = useJob(jobId);
  const labelInput = useRef<HTMLInputElement>(null);
  const handled = useRef<string | null>(null);
  const running = submitting || (!!jobId && (!status || !isFinal(status.state)));
  const labelOk = LABEL_PATTERN.test(label);

  useEffect(() => { labelInput.current?.focus(); }, []);
  useEffect(() => { onRunningChange(running); }, [running, onRunningChange]);
  useEffect(() => () => onRunningChange(false), [onRunningChange]);

  useEffect(() => {
    if (!jobId || status?.job_id !== jobId || status.state !== "succeeded" || handled.current === jobId) return;
    handled.current = jobId;
    onSucceeded(sceneIds(status.result));
  }, [jobId, status, onSucceeded]);

  const start = async () => {
    if (!labelOk || running) return;
    setError(null);
    setSubmitting(true);
    try {
      const accepted = await dataApi.acquire({
        label, ...(draft.roi ? { roi: draft.roi } : { bbox: draft.bbox }), emit_id: includeEmit ? draft.pair.emit_id : null, s2_ids: draft.pair.s2_ids,
        ...(isComposite ? { s2_composite: method } : {}),
      });
      setJobId(accepted.job_id);
    } catch (e) {
      setError(dataError(e, "Impossible de lancer l'acquisition."));
    } finally {
      setSubmitting(false);
    }
  };

  const cancel = () => {
    if (jobId) api.cancelJob(jobId).catch((e) => setError(dataError(e, "Annulation impossible.")));
  };

  return (
    <section className="data-section data-acquire" aria-labelledby="data-acquire-title">
      <div className="data-row data-row--spread">
        <h3 id="data-acquire-title">5. Acquisition et préparation</h3>
        <button type="button" className="btn btn--ghost data-btn--small" onClick={onClose} disabled={running}>
          Fermer
        </button>
      </div>
      <dl className="kv data-kv">
        <dt>EMIT</dt>
        <dd>{draft.emit ? fmtDateTime(draft.emit.datetime) : "—"} <span className="mono data-id">{draft.pair.emit_id}</span></dd>
        <dt>Sentinel-2</dt>
        <dd>
          {isComposite ? `composite de ${draft.pair.s2_dates.length} dates (${draft.pair.s2_dates.map(fmtDate).join(", ")})` : fmtDate(draft.pair.s2_dates[0] ?? "")}
          {" · tuiles "}
          {draft.s2.length ? [...new Set(draft.s2.map((i) => i.mgrs))].join(", ") : draft.pair.s2_ids.join(", ")}
        </dd>
        <dt>Découpage</dt>
        <dd>{draft.roi
          ? `polygone (${draft.roi.coordinates[0].length - 1} sommets) : pixels hors polygone mis à « sans donnée »`
          : "rectangle de l'emprise"}</dd>
      </dl>
      <fieldset className="data-fieldset" disabled={running}>
        <legend className="visually-hidden">Paramètres de l'acquisition</legend>
        <label className="field">
          Libellé (utilisé dans l'identifiant des scènes)
          <input ref={labelInput} type="text" value={label} maxLength={64} spellCheck={false}
            aria-invalid={!labelOk} aria-describedby="data-label-help"
            onChange={(e) => setLabel(e.target.value.trim())} />
        </label>
        <p id="data-label-help" className={`small ${labelOk ? "muted" : "error"}`}>
          Lettres, chiffres, « - », « _ » ou « . » (64 caractères max.), sans espace.
        </p>
        <label className="field check">
          <input type="checkbox" checked={includeEmit} onChange={(e) => setIncludeEmit(e.target.checked)} />
          Inclure l’image EMIT
        </label>
        {includeEmit && credentials?.earthdata === "missing" && (
          <p className="data-hint small">Téléchargement EMIT indisponible. Décochez cette option pour acquérir Sentinel-2 seul.</p>
        )}
        {isComposite && (
          <>
            <label className="field">
              Combinaison des dates Sentinel-2
              <select value={method} aria-describedby={__DEV_INFO__ ? "data-composite-help" : undefined}
                onChange={(e) => setMethod(e.target.value as "median" | "mean")}>
                <option value="median">Médiane (recommandée)</option>
                <option value="mean">Moyenne</option>
              </select>
            </label>
            {__DEV_INFO__ && <p id="data-composite-help" className="muted small">
              Nuages, ombres et neige sont retirés pixel par pixel (couche SCL) avant la combinaison. La médiane
              n'est pas faussée par un nuage oublié ; les dates utilisées sont enregistrées pour chaque pixel.
            </p>}
          </>
        )}
      </fieldset>
      <div className="data-row">
        <button type="button" className="btn" onClick={() => void start()} disabled={!labelOk || running}>
          {running ? "Acquisition en cours…" : "Lancer l'acquisition"}
        </button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {pollError && <p className="error" role="alert">Suivi de la tâche interrompu : {pollError}</p>}
      {status && jobId && status.job_id === jobId && (
        <JobProgress status={status} onCancel={cancel} />
      )}
    </section>
  );
}
