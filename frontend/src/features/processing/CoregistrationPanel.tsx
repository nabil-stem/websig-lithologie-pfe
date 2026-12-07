import { useEffect, useState } from "react";
import {
  api,
  m5Api,
  type CoregistrationParams,
  type HsiDirectReport,
  type JobFile,
  type RegistrationReport,
  type SceneSummary,
} from "../../api/client";

import { JobProgress } from "./JobProgress";
import { RegistrationReportView } from "./RegistrationReportView";
import { useJob } from "./useJob";
import { isPrimary, useKeydown } from "../../shortcuts";

type Mode = "fusion" | "hsi";

const DEFAULTS: CoregistrationParams = {
  band: "B08", fc: 0.15, window_px: 128, export_cog: true, sharpening: "hybrid", hsi_bin: 2,
};

function notify(title: string, body: string) {
  if ("Notification" in window && Notification.permission === "granted") {
    new Notification(title, { body });
  }
}

export function CoregistrationPanel({ active, onCubeReady, preselect }: {
  active: boolean;
  onCubeReady?: (jobId: string) => void;
  /** Scene ids preselected from the Données tab (« Utiliser pour le recalage »). */
  preselect: { hsi: string; msi: string } | null;
}) {
  const [scenes, setScenes] = useState<SceneSummary[]>([]);
  const [hsiId, setHsiId] = useState("");
  const [msiId, setMsiId] = useState("");
  const [params, setParams] = useState<CoregistrationParams>(DEFAULTS);
  const [mode, setMode] = useState<Mode>("fusion");
  const [hsiReport, setHsiReport] = useState<HsiDirectReport | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [report, setReport] = useState<RegistrationReport | null>(null);
  const [files, setFiles] = useState<JobFile[]>([]);
  const [toast, setToast] = useState<string | null>(null);
  const { status, error, missing } = useJob(jobId);

  useEffect(() => {
    if (!preselect) return;
    setHsiId(preselect.hsi);
    setMsiId(preselect.msi);
    setMode("fusion");
  }, [preselect]);

  useEffect(() => {
    if (!active) return;
    let current = true;
    api
      .scenes()
      .then((list) => {
        if (!current) return;
        setScenes(list);
        const selectScene = (selected: string, kind: SceneSummary["kind"]) =>
          list.some((s) => s.scene_id === selected) ? selected : list.find((s) => s.kind === kind)?.scene_id ?? "";
        setHsiId((currentId) => selectScene(currentId, "hsi"));
        setMsiId((currentId) => selectScene(currentId, "msi"));
      })
      .catch((e: Error) => current && setSubmitError(e.message));
    return () => { current = false; };
  }, [active]);

  useEffect(() => {
    if (!jobId || status?.job_id !== jobId) return;
    if (status.state === "succeeded" && status.kind === "hsi_direct") {
      Promise.all([m5Api.hsiDirectReport(jobId), api.jobFiles(jobId)])
        .then(([r, f]) => {
          setHsiReport(r);
          setFiles(f);
          onCubeReady?.(jobId);
          const msg = `${r.fusion.band_count} bandes, ${r.fusion.width} × ${r.fusion.height} px à ${r.fusion.resolution_m} m`;
          setToast(`Cube hyperspectral prêt — ${msg}`);
          notify("Cube hyperspectral prêt", msg);
        })
        .catch((e: Error) => setSubmitError(e.message));
    } else if (status.state === "succeeded") {
      Promise.all([api.coregistrationReport(jobId), api.jobFiles(jobId)])
        .then(([r, f]) => {
          setReport(r);
          setFiles(f);
          if (r.fusion) onCubeReady?.(jobId);
          const msg = `RMSE ${r.rmse.before_m.toFixed(1)} → ${r.rmse.after_m.toFixed(1)} m`;
          setToast(`Recalage terminé — ${msg}`);
          notify("Recalage terminé", msg);
        })
        .catch((e: Error) => setSubmitError(e.message));
    } else if (status.state === "failed") {
      setToast(status.kind === "hsi_direct" ? "La préparation du cube a échoué" : "Le recalage a échoué");
      notify("Traitement", "Échec du traitement");
    }
  }, [jobId, status?.state]); // eslint-disable-line react-hooks/exhaustive-deps

  // Ctrl+Entrée launches, with the same guard as the button (both scenes chosen, nothing running).
  useKeydown((e) => {
    if (!isPrimary(e) || e.key !== "Enter" || !ready || running) return;
    void start();
    return true;
  }, active);

  const start = async () => {
    setSubmitting(true);
    setSubmitError(null);
    setReport(null);
    setHsiReport(null);
    setFiles([]);
    setToast(null);
    if ("Notification" in window && Notification.permission === "default") {
      void Notification.requestPermission();
    }
    try {
      const accepted = mode === "hsi"
        ? await m5Api.startHsiDirect(hsiId, { hsi_bin: params.hsi_bin })
        : await api.startCoregistration(hsiId, msiId, params);
      setJobId(accepted.job_id);
    } catch (e) {
      setSubmitError(e instanceof Error ? e.message : String(e));
    } finally {
      setSubmitting(false);
    }
  };

  const hsi = scenes.filter((s) => s.kind === "hsi");
  const msi = scenes.filter((s) => s.kind === "msi");
  const running = submitting || (!!jobId && !missing && (!status || status.state === "queued" || status.state === "running"));
  const ready = mode === "hsi" ? !!hsiId : !!hsiId && !!msiId;

  return (
    <section className="panel">
      <h2>{mode === "hsi" ? "Cube hyperspectral seul (EMIT)" : "Recalage HSI → grille Sentinel-2"}</h2>
      <div className="data-row" role="radiogroup" aria-label="Mode de préparation du cube">
        <label className="field check">
          <input type="radio" name="cube-mode" checked={mode === "fusion"} disabled={running}
            onChange={() => setMode("fusion")} />
          Fusion EMIT + Sentinel-2 (10 m)
        </label>
        <label className="field check">
          <input type="radio" name="cube-mode" checked={mode === "hsi"} disabled={running}
            onChange={() => setMode("hsi")} />
          EMIT seul (hyperspectral direct, 60 m)
        </label>
      </div>
      {__DEV_INFO__ && <p className="muted small">
        {mode === "hsi"
          ? "Le géologue travaille directement sur l'image hyperspectrale : ni Sentinel-2, ni recalage, ni fusion. "
            + "Le cube EMIT est projeté en UTM à sa résolution native et sert à l'annotation (M4) et au démélange (M5)."
          : "Corrélation de phase pondérée (Hann + passe-bas gaussien) sur fenêtres glissantes, modèle "
            + "parcimonieux et export du cube fusionné en COG."}
      </p>}

      <label className="field">
        Image hyperspectrale
        <select value={hsiId} onChange={(e) => setHsiId(e.target.value)}>
          {hsi.length === 0 && <option value="">— aucune scène —</option>}
          {hsi.map((s) => (
            <option key={s.scene_id} value={s.scene_id}>
              {s.sensor} · {s.acquired_at.slice(0, 16).replace("T", " ")} · {s.bands.length} bandes
            </option>
          ))}
        </select>
      </label>
      {mode === "hsi" && (
        <label className="field">
          Bandes EMIT
          <select value={params.hsi_bin}
            onChange={(e) => setParams({ ...params, hsi_bin: Number(e.target.value) as 1 | 2 })}>
            <option value={2}>Moyenne de 2 bandes voisines (≈ 15 nm, cube 2× plus léger)</option>
            <option value={1}>Bandes natives (≈ 7,5 nm)</option>
          </select>
        </label>
      )}
      {mode === "fusion" && (
      <label className="field">
        Référence Sentinel-2
        <select value={msiId} onChange={(e) => setMsiId(e.target.value)}>
          {msi.length === 0 && <option value="">— aucune scène —</option>}
          {msi.map((s) => (
            <option key={s.scene_id} value={s.scene_id}>
              {s.sensor} · {s.acquired_at.slice(0, 16).replace("T", " ")}
            </option>
          ))}
        </select>
      </label>
      )}

      <details hidden={mode === "hsi"}>
        <summary>Paramètres avancés</summary>
        <div className="grid2">
          <label className="field">
            Bande de référence
            <select value={params.band} onChange={(e) => setParams({ ...params, band: e.target.value as "B04" | "B08" })}>
              <option value="B08">B08 (PIR, 833 nm)</option>
              <option value="B04">B04 (rouge, 665 nm)</option>
            </select>
          </label>
          <label className="field">
            Fenêtre (px de 60 m)
            <select value={params.window_px} onChange={(e) => setParams({ ...params, window_px: Number(e.target.value) })}>
              {[64, 96, 128, 192].map((v) => (
                <option key={v} value={v}>{v} px ({((v * 60) / 1000).toFixed(1)} km)</option>
              ))}
            </select>
          </label>
          <label className="field">
            Coupure fc : {params.fc.toFixed(2)} cycle/px
            <input type="range" min={0.05} max={0.45} step={0.01} value={params.fc}
              onChange={(e) => setParams({ ...params, fc: Number(e.target.value) })} />
          </label>
          <label className="field check">
            <input type="checkbox" checked={params.export_cog}
              onChange={(e) => setParams({ ...params, export_cog: e.target.checked })} />
            Produire le tenseur fusionné (COG 10 m)
          </label>
          <label className="field">
            Passage de l'EMIT à 10 m
            <select value={params.sharpening} disabled={!params.export_cog}
              onChange={(e) => setParams({ ...params, sharpening: e.target.value as CoregistrationParams["sharpening"] })}>
              <option value="hybrid">Hybride : détail Sentinel-2, creux SWIR conservés</option>
              <option value="bilinear">Bilinéaire : interpolation seule</option>
              <option value="mhfu">MHFU-former (apprentissage profond)</option>
            </select>
            {params.export_cog && params.sharpening === "mhfu" && (
              <span className="muted small">Requiert les bandes natives EMIT et les dix bandes Sentinel-2.</span>
            )}
          </label>
          <label className="field">
            Bandes EMIT
            <select value={params.hsi_bin} disabled={!params.export_cog}
              onChange={(e) => setParams({ ...params, hsi_bin: Number(e.target.value) as 1 | 2 })}>
              <option value={2}>Moyenne de 2 bandes voisines (≈ 15 nm, cube 2× plus léger)</option>
              <option value={1}>Bandes natives (≈ 7,5 nm)</option>
            </select>
          </label>
        </div>
      </details>

      <button className="btn" onClick={start} disabled={!ready || running}
        aria-keyshortcuts="Control+Enter" title="Ctrl+Entrée">
        {mode === "hsi"
          ? (running ? "Préparation en cours…" : "Préparer le cube hyperspectral")
          : (running ? "Recalage en cours…" : "Lancer le recalage")}
      </button>
      {submitError && <p className="error">{submitError}</p>}
      {error && <p className="error">{error}</p>}
      {status && jobId && <JobProgress status={status} onCancel={() => void api.cancelJob(jobId)} />}
      {toast && (
        <div className="toast" role="alert" onClick={() => setToast(null)}>
          {toast}
        </div>
      )}
      {report && jobId && <RegistrationReportView report={report} files={files} jobId={jobId} />}
      {hsiReport && (
        <div className="report">
          <h3>Cube hyperspectral (EMIT seul)</h3>
          <dl className="kv">
            <dt>Scène</dt><dd className="mono">{hsiReport.inputs.hsi.scene_id}</dd>
            <dt>Bandes</dt><dd>{hsiReport.fusion.band_count} (moyenne par {hsiReport.fusion.hsi_bin})</dd>
            <dt>Grille</dt>
            <dd>{hsiReport.fusion.width} × {hsiReport.fusion.height} px à {hsiReport.fusion.resolution_m} m, {hsiReport.fusion.crs}</dd>
            <dt>Taille</dt><dd>{(hsiReport.fusion.size_bytes / 1e6).toFixed(0)} Mo</dd>
          </dl>
          <p className="muted small">
            Cube actif pour l'annotation (Alt+3) et le démélange (Alt+4). {hsiReport.limitations.join(" ")}
          </p>
        </div>
      )}
    </section>
  );
}
