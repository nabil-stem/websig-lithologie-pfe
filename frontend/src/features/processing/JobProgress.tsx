import type { JobSummary } from "../../api/client";

const STATE_LABELS: Record<JobSummary["state"], string> = {
  queued: "En file d'attente",
  running: "En cours",
  succeeded: "Terminé",
  failed: "Échec",
  cancelled: "Annulé",
};

export function jobStateLabel(job: JobSummary) {
  if (job.state === "running" && job.step === "acquisition_retry") return "En attente de reprise";
  if (job.state === "failed" && job.step === "interrompu") return "Interrompu";
  return STATE_LABELS[job.state];
}

export function JobProgress({ status, onCancel }: { status: JobSummary & { error?: string | null }; onCancel?: () => void }) {
  const pct = Math.round(status.progress * 100);
  const active = status.state === "queued" || status.state === "running";
  return (
    <div className={`job job--${status.state}`} role="status" aria-live="polite">
      <div className="job__head">
        <strong>{jobStateLabel(status)}</strong>
        <span className="job__pct">{pct} %</span>
      </div>
      <div className="progress" aria-label="Progression">
        <div className="progress__bar" style={{ width: `${pct}%` }} />
      </div>
      <div className="job__msg">
        {status.error ?? (status.message || status.step || "—")}
      </div>
      {active && onCancel && !status.cancel_requested && (
        <button className="btn btn--ghost" onClick={onCancel}>
          Annuler
        </button>
      )}
    </div>
  );
}
