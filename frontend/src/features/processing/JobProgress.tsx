import type { JobStatus } from "../../api/client";

const LABELS: Record<JobStatus["state"], string> = {
  queued: "En file d'attente",
  running: "En cours",
  succeeded: "Terminé",
  failed: "Échec",
  cancelled: "Annulé",
};

export function JobProgress({ status, onCancel }: { status: JobStatus; onCancel?: () => void }) {
  const pct = Math.round(status.progress * 100);
  const active = status.state === "queued" || status.state === "running";
  return (
    <div className={`job job--${status.state}`} role="status" aria-live="polite">
      <div className="job__head">
        <strong>{LABELS[status.state]}</strong>
        <span className="job__pct">{pct} %</span>
      </div>
      <div className="progress" aria-label="Progression">
        <div className="progress__bar" style={{ width: `${pct}%` }} />
      </div>
      <div className="job__msg">
        {status.error ?? (status.message || status.step || "—")}
      </div>
      {active && onCancel && (
        <button className="btn btn--ghost" onClick={onCancel}>
          Annuler
        </button>
      )}
    </div>
  );
}
