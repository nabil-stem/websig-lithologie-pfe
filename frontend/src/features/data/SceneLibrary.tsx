import { useMemo, useState } from "react";
import type { SceneSummary } from "../../api/client";
import { fmtDate, fmtDateTime, utcDay } from "./dataUtils";

export interface SceneCouple { hsi: SceneSummary; msi: SceneSummary }

/** Acquisition label of a prepared scene id: `{sensor}_{YYYYMMDDTHHMMSS}_{label}`. */
const sceneLabel = (sceneId: string) => sceneId.split("_").slice(2).join("_");

/** hsi + msi couples, newest first: same UTC day, or same acquisition (a Sentinel-2 composite is
 *  dated by its Sentinel-2 date nearest to EMIT, which may be a few days away). */
export function sceneCouples(scenes: SceneSummary[]): SceneCouple[] {
  const couples: SceneCouple[] = [];
  for (const hsi of scenes.filter((s) => s.kind === "hsi")) {
    const together = (msi: SceneSummary) => utcDay(msi.acquired_at) === utcDay(hsi.acquired_at)
      || (sceneLabel(msi.scene_id) !== "" && sceneLabel(msi.scene_id) === sceneLabel(hsi.scene_id));
    for (const msi of scenes.filter((s) => s.kind === "msi" && together(s))) {
      couples.push({ hsi, msi });
    }
  }
  return couples.sort((a, b) => b.hsi.acquired_at.localeCompare(a.hsi.acquired_at));
}

/** 6. Prepared scenes (data/interim): preview on the map, delete with in-UI confirmation, send to Recalage. */
export function SceneLibrary({ scenes, loading, error, highlight, previewed, previewBusy, onRefresh, onTogglePreview,
  onDelete, onUseCouple }: {
  scenes: SceneSummary[] | null;
  loading: boolean;
  error: string | null;
  highlight: string[];
  previewed: Set<string>;
  previewBusy: Set<string>;
  onRefresh: () => void;
  onTogglePreview: (scene: SceneSummary) => void;
  onDelete: (scene: SceneSummary) => Promise<boolean>;
  onUseCouple: (couple: SceneCouple) => void;
}) {
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const couples = useMemo(() => sceneCouples(scenes ?? []), [scenes]);
  const sorted = useMemo(() => [...(scenes ?? [])].sort((a, b) => b.acquired_at.localeCompare(a.acquired_at)), [scenes]);

  const remove = async (scene: SceneSummary) => {
    setDeleting(scene.scene_id);
    const ok = await onDelete(scene);
    setDeleting(null);
    if (ok) setConfirmId(null);
  };

  return (
    <section className="data-section" aria-labelledby="data-library-title" aria-busy={loading}>
      <div className="data-row data-row--spread">
        <h3 id="data-library-title">6. Bibliothèque de scènes</h3>
        <button type="button" className="btn btn--ghost data-btn--small" onClick={onRefresh} disabled={loading}>
          {loading ? "Actualisation…" : "Actualiser"}
        </button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {scenes && scenes.length === 0 && (
        <p className="muted small">Aucune scène préparée : lancez une acquisition à partir d'une paire recommandée.</p>
      )}

      {couples.length > 0 && (
        <>
          <h4 className="data-subtitle">Couples HSI + Sentinel-2 (même jour ou même acquisition)</h4>
          <ul className="list">
            {couples.map((c) => (
              <li key={`${c.hsi.scene_id}|${c.msi.scene_id}`} className="data-card">
                <div>
                  <strong>{fmtDate(c.hsi.acquired_at)}</strong>
                  <span className="muted small"> · {c.hsi.sensor} + Sentinel-2</span>
                </div>
                <div className="muted mono data-id">{c.hsi.scene_id}</div>
                <div className="muted mono data-id">{c.msi.scene_id}</div>
                <button type="button" className="btn" onClick={() => onUseCouple(c)}>Utiliser pour le recalage</button>
              </li>
            ))}
          </ul>
        </>
      )}

      {sorted.length > 0 && <h4 className="data-subtitle">Scènes ({sorted.length})</h4>}
      <ul className="list">
        {sorted.map((s) => {
          const shown = previewed.has(s.scene_id);
          const busy = previewBusy.has(s.scene_id);
          const isNew = highlight.includes(s.scene_id);
          return (
            <li key={s.scene_id} className={`data-card ${isNew ? "data-card--new" : ""}`}>
              <div className="data-row data-row--spread">
                <span>
                  <strong>{s.sensor}</strong> · {s.kind.toUpperCase()} · {fmtDateTime(s.acquired_at)} ·{" "}
                  {s.bands.length} bandes
                </span>
                {isNew && <span className="data-tag">Nouvelle</span>}
              </div>
              <div className="muted mono data-id">{s.scene_id}</div>
              {confirmId === s.scene_id ? (
                <div className="data-confirm" role="group" aria-label={`Confirmer la suppression de ${s.scene_id}`}>
                  <p className="small">Supprimer définitivement cette scène et ses fichiers préparés ?</p>
                  <div className="data-row">
                    <button type="button" className="btn data-btn--danger" disabled={deleting === s.scene_id}
                      onClick={() => void remove(s)}>
                      {deleting === s.scene_id ? "Suppression…" : "Oui, supprimer"}
                    </button>
                    <button type="button" className="btn btn--ghost" disabled={deleting === s.scene_id}
                      onClick={() => setConfirmId(null)}>
                      Annuler
                    </button>
                  </div>
                </div>
              ) : (
                <div className="data-row">
                  <button type="button" className="btn btn--ghost data-btn--small" aria-pressed={shown} disabled={busy}
                    aria-label={`${shown ? "Masquer l'aperçu" : "Aperçu"} de ${s.scene_id}`}
                    onClick={() => onTogglePreview(s)}>
                    {busy ? "Chargement…" : shown ? "Masquer l'aperçu" : "Aperçu"}
                  </button>
                  <button type="button" className="btn btn--ghost data-btn--small"
                    aria-label={`Supprimer ${s.scene_id}`} onClick={() => setConfirmId(s.scene_id)}>
                    Supprimer
                  </button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
