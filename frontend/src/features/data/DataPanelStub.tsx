// PFE 1 territory — placeholder until the search/import components land.
import { useEffect, useState } from "react";

interface SceneSummary {
  scene_id: string;
  sensor: string;
  kind: string;
  acquired_at: string;
  bands: unknown[];
}

export function DataPanelStub() {
  const [scenes, setScenes] = useState<SceneSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/data/scenes")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.statusText))))
      .then(setScenes)
      .catch((e: Error) => setError(e.message));
  }, []);

  return (
    <section className="panel">
      <h2>Scènes préparées</h2>
      <p className="muted">
        Recherche, téléchargement et découpage : composants du PFE 1 (routes <code>/api/data/…</code>).
      </p>
      {error && <p className="error">{error}</p>}
      {scenes && scenes.length === 0 && <p className="muted">Aucune scène dans data/interim.</p>}
      <ul className="list">
        {scenes?.map((s) => (
          <li key={s.scene_id}>
            <strong>{s.sensor}</strong> · {s.kind.toUpperCase()} · {s.acquired_at.slice(0, 10)} ·{" "}
            {s.bands.length} bandes
            <div className="muted mono">{s.scene_id}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}
