import { useEffect, useState } from "react";
import { api, isFinal, type JobSummary } from "../../api/client";
import { JobProgress, jobStateLabel } from "./JobProgress";

const NAMES: Record<string, string> = {
  acquisition: "Acquisition d’images",
  coregistration: "Recalage",
  hsi_direct: "Préparation du cube EMIT",
  segmentation: "Segmentation",
  unmixing: "Démélange spectral",
  report: "Rapport géologique",
  demo: "Diagnostic de la file",
};

const jobName = (job: JobSummary) => NAMES[job.kind] ?? "Traitement";

export function JobActivity() {
  const [jobs, setJobs] = useState<JobSummary[] | null>(null);
  const [offline, setOffline] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [cancelFeedback, setCancelFeedback] = useState<{ text: string; error: boolean } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await api.jobs(controller.signal);
        if (controller.signal.aborted) return;
        setJobs(next);
        setOffline(false);
      } catch {
        if (controller.signal.aborted) return;
        setOffline(true);
      }
      timer = setTimeout(poll, 2500);
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);

  const active = jobs?.filter((job) => !isFinal(job.state)) ?? [];
  const recent = jobs?.filter((job) => isFinal(job.state)) ?? [];
  const first = active[0];

  async function cancelJob(jobId: string) {
    setCancelFeedback(null);
    try {
      await api.cancelJob(jobId);
    } catch {
      setCancelFeedback({ text: "Impossible de demander l’annulation. Réessayez.", error: true });
    }
  }

  async function cancelAll() {
    if (!window.confirm("Annuler tous les traitements en cours et en attente sur le serveur ?")) return;
    setCancelling(true);
    setCancelFeedback(null);
    try {
      const { requested } = await api.cancelAllJobs();
      const text = requested === 0 ? "Aucun traitement à annuler."
        : requested === 1 ? "Annulation demandée pour un traitement."
          : `Annulation demandée pour ${requested} traitements.`;
      setCancelFeedback({ text, error: false });
    } catch {
      setCancelFeedback({ text: "Impossible de demander l’annulation. Réessayez.", error: true });
    } finally {
      setCancelling(false);
    }
  }

  return (
    <>
      <button type="button" className="btn btn--ghost btn--small" title={first?.message || undefined} popoverTarget="job-activity">
        Traitements
        {offline ? " · suivi indisponible" : first && (
          <> · {jobName(first)} {first.state === "queued" ? "en attente" : `${Math.round(first.progress * 100)} %`}
            {active.length > 1 && ` (+${active.length - 1})`}</>
        )}
      </button>
      <section id="job-activity" popover="auto" className="activity-panel" aria-labelledby="activity-heading">
        <div className="shortcut-head">
          <h2 id="activity-heading">Journal des traitements</h2>
          <button type="button" className="btn btn--ghost btn--small" popoverTarget="job-activity"
            popoverTargetAction="hide">Fermer</button>
        </div>
        {offline && <p className="data-warning" role="status">Suivi indisponible. Reconnexion en cours…</p>}
        {jobs === null ? (!offline && <p>Chargement…</p>) : (
          <>
            <h3>{offline ? "Dernière activité connue" : "En cours et en attente"}</h3>
            {active.length > 0 && (
              <button type="button" className="btn btn--small data-btn--danger" onClick={cancelAll}
                disabled={offline || cancelling || active.every((job) => job.cancel_requested)}>
                Annuler tous les traitements
              </button>
            )}
            {cancelFeedback && (
              <p className={cancelFeedback.error ? "error" : "small"} role={cancelFeedback.error ? "alert" : "status"}>
                {cancelFeedback.text}
              </p>
            )}
            {active.length === 0 && <p>Aucun traitement en cours.</p>}
            {active.map((job) => (
              <article key={job.job_id}>
                <h4>{jobName(job)} <time dateTime={job.created_at}>{formatTime(job.created_at)}</time></h4>
                <JobProgress status={job} onCancel={job.step === "acquisition_retry" && !offline
                  ? () => void cancelJob(job.job_id) : undefined} />
              </article>
            ))}
            {recent.length > 0 && (
              <>
                <h3>Historique récent</h3>
                <ul className="list">{recent.map((job) => (
                  <li key={job.job_id}>
                    {jobName(job)} · {jobStateLabel(job)} <time dateTime={job.created_at}>{formatTime(job.created_at)}</time>
                  </li>
                ))}</ul>
              </>
            )}
          </>
        )}
      </section>
    </>
  );
}

function formatTime(date: string) {
  return new Date(date).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" });
}
