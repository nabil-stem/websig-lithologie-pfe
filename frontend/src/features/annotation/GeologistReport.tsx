import { useEffect, useState } from "react";
import { annotationApi, api, type ReportRequest, type ReportSummary } from "../../api/client";
import { JobProgress } from "../processing/JobProgress";
import { useJob } from "../processing/useJob";

const AUTHOR_KEY = "websig.report.author";
const draftKey = (segmentationJobId: string) => `websig.report.draft.${segmentationJobId}`;
const DEFAULT_TITLE = "Cartographie lithologique semi-automatique";

function loadDraft(segmentationJobId: string): ReportRequest {
  const identity = safeParse<Pick<ReportRequest, "author" | "organisation">>(localStorage.getItem(AUTHOR_KEY));
  const draft = safeParse<ReportRequest>(localStorage.getItem(draftKey(segmentationJobId)));
  return {
    title: draft?.title ?? DEFAULT_TITLE,
    author: draft?.author ?? identity?.author ?? "",
    organisation: draft?.organisation ?? identity?.organisation ?? "",
    notes: draft?.notes ?? "",
  };
}

function safeParse<T>(text: string | null): T | null {
  try { return text ? (JSON.parse(text) as T) : null; } catch { return null; }
}

/** Rapport géologique : l'interprétation du géologue + figures générées (carte, spectres, recalage). */
export function GeologistReport({ segmentationJobId }: { segmentationJobId: string }) {
  const [form, setForm] = useState<ReportRequest>(() => loadDraft(segmentationJobId));
  const [jobId, setJobId] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const { status, error } = useJob(jobId);

  useEffect(() => { setForm(loadDraft(segmentationJobId)); setJobId(null); }, [segmentationJobId]);
  useEffect(() => {   // the geologist's text is never lost on reload
    localStorage.setItem(draftKey(segmentationJobId), JSON.stringify(form));
    localStorage.setItem(AUTHOR_KEY, JSON.stringify({ author: form.author, organisation: form.organisation }));
  }, [form, segmentationJobId]);

  const running = status?.state === "queued" || status?.state === "running";
  const summary = status?.state === "succeeded" ? (status.result as unknown as ReportSummary) : null;
  const set = (key: keyof ReportRequest) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  const submit = async () => {
    setSubmitError(null);
    try {
      const accepted = await annotationApi.startReport(segmentationJobId, { ...form, title: form.title.trim() || DEFAULT_TITLE });
      setJobId(accepted.job_id);
    } catch (e) {
      setSubmitError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <section className="annotation-stack" aria-label="Rapport géologique">
      <h3>Rapport géologique</h3>
      <p className="muted small">
        Rapport imprimable (PDF) avec carte, schéma de traitement, spectres, profondeurs de bande, recalage et
        contrôles qualité, plus un dossier ZIP (figures PNG 300 dpi et SVG, tableaux CSV, couches SIG).
      </p>
      <label className="field">Titre
        <input type="text" maxLength={160} value={form.title} onChange={set("title")} disabled={running} />
      </label>
      <div className="annotation-actions">
        <label className="field">Auteur
          <input type="text" maxLength={120} value={form.author} onChange={set("author")} disabled={running} />
        </label>
        <label className="field">Organisme
          <input type="text" maxLength={160} value={form.organisation} onChange={set("organisation")} disabled={running} />
        </label>
      </div>
      <label className="field">Interprétation du géologue
        <textarea className="report-notes" rows={7} maxLength={20000} value={form.notes} onChange={set("notes")} disabled={running}
          placeholder={"# Observations de terrain\nFaciès reconnus, comparaison avec la carte géologique et les sondages…\n\n- point à vérifier\n- point à vérifier"} />
        <span className="muted small">Ligne vide = nouveau paragraphe · « - » en début de ligne = liste · « # » = intertitre. Brouillon enregistré dans ce navigateur.</span>
      </label>
      <button type="button" className="btn" onClick={submit} disabled={running}>
        {running ? "Génération en cours…" : summary ? "Régénérer le rapport" : "Générer le rapport"}
      </button>
      {submitError && <p role="alert" className="annotation-warning">{submitError}</p>}
      {error && <p role="alert" className="annotation-warning">Suivi interrompu : {error}</p>}
      {status && !summary && <JobProgress status={status} onCancel={jobId ? () => void api.cancelJob(jobId) : undefined} />}
      {summary && jobId && <div className="report-ready" role="status">
        <strong>Rapport prêt</strong> · {summary.figures.length} figures
        <ul className="files">
          <li><a href={annotationApi.reportUrl(jobId)} target="_blank" rel="noopener noreferrer">Ouvrir le rapport (imprimer → PDF)</a></li>
          <li><a href={annotationApi.fileUrl(jobId, summary.files.zip)} download>
            Dossier complet ZIP ({(summary.zip_size_bytes / 1e6).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Mo)
          </a></li>
        </ul>
        <details><summary>Figures</summary>
          <ol className="small">{summary.figures.map((f) => <li key={f.key}>{f.title}</li>)}</ol>
        </details>
      </div>}
    </section>
  );
}
