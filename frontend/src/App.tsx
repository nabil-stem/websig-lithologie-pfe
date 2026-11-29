import type { Map as MlMap } from "maplibre-gl";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Health } from "./api/client";
import { DataPanelStub } from "./features/data/DataPanelStub";
import { CoregistrationPanel } from "./features/processing/CoregistrationPanel";
import { JobProgress } from "./features/processing/JobProgress";
import { useJob } from "./features/processing/useJob";
import { SpectralInspector } from "./features/processing/SpectralInspector";
import { MapCanvas, type MapClick } from "./map/MapCanvas";

type Tab = "data" | "m3" | "m4";

const TABS: { id: Tab; label: string; owner: string }[] = [
  { id: "data", label: "Données", owner: "PFE 1" },
  { id: "m3", label: "Recalage", owner: "M3" },
  { id: "m4", label: "Annotation", owner: "M4" },
];

function HealthBadge() {
  const [health, setHealth] = useState<Health | null>(null);
  const [down, setDown] = useState(false);
  useEffect(() => {
    let alive = true;
    const check = () =>
      api
        .health()
        .then((h) => alive && (setHealth(h), setDown(false)))
        .catch(() => alive && setDown(true));
    void check();
    const t = setInterval(check, 10_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);
  const ok = !down && health?.queue === "ok";
  const label = down
    ? "API hors ligne"
    : !health
      ? "…"
      : health.queue === "ok"
        ? "API + file Celery OK"
        : health.queue === "memory"
          ? "API (file en mémoire)"
          : "File Celery indisponible";
  return <span className={`badge ${ok ? "badge--ok" : "badge--warn"}`}>{label}</span>;
}

/** Diagnostic: dummy Celery task proving API → Redis → worker → progress bar. */
function QueueSelfTest() {
  const [jobId, setJobId] = useState<string | null>(null);
  const { status } = useJob(jobId);
  return (
    <details className="panel selftest">
      <summary className="muted small">Diagnostic de la file de tâches</summary>
      <button className="btn btn--ghost" onClick={async () => setJobId((await api.startDemo()).job_id)}>
        Lancer une tâche de test
      </button>
      {status && jobId && <JobProgress status={status} />}
    </details>
  );
}

function AnnotationPanel({ lastClick, cubeJobId }: { lastClick: MapClick | null; cubeJobId: string | null }) {
  return (
    <section className="panel">
      <h2>Inspecteur spectral</h2>
      <SpectralInspector cubeJobId={cubeJobId} click={lastClick} />
      <p className="legend muted">
        Tirets : creux d'absorption diagnostiques (Fe³⁺, Al-OH, Si-OH, CO₃) ; pointillés : indice
        faible carbonate-fluorapatite ; bandes grisées : absorption atmosphérique (inutilisables).
      </p>
      <p className="muted small">Graines, propagation et polygones : jalons J6–J8 (moteur prêt côté serveur).</p>
    </section>
  );
}

const CUBE_KEY = "websig.lastCubeJob";
const FUSED = "fused_cube.tif";

/** Shows the fused cube as a 10 m true-colour layer (S2 B04/B03/B02 = bands 3,2,1) and frames it. */
function useCubeLayer(map: MlMap | null, jobId: string | null) {
  useEffect(() => {
    if (!map || !jobId) return;
    const id = "fused-rgb";
    if (map.getLayer(id)) map.removeLayer(id);
    if (map.getSource(id)) map.removeSource(id);
    map.addSource(id, { type: "raster", tiles: [api.tileUrl(jobId, FUSED, "3,2,1")], tileSize: 256 });
    map.addLayer({ id, type: "raster", source: id, paint: { "raster-opacity": 0.9 } }, "aoi-line");
    api
      .rasterInfo(jobId, FUSED)
      .then((info) => {
        const [w, s, e, n] = info.bounds_wgs84;
        map.fitBounds([[w, s], [e, n]], { padding: 40, duration: 800 });
      })
      .catch(() => undefined);
  }, [map, jobId]);
}

export default function App() {
  const [tab, setTab] = useState<Tab>("m3");
  const [lastClick, setLastClick] = useState<MapClick | null>(null);
  const [cubeJobId, setCubeJobId] = useState<string | null>(() => localStorage.getItem(CUBE_KEY));
  const [map, setMap] = useState<MlMap | null>(null);
  const mapReady = useRef(setMap);
  useCubeLayer(map, cubeJobId);
  const onCube = useCallback((id: string) => {
    localStorage.setItem(CUBE_KEY, id);
    setCubeJobId(id);
  }, []);

  return (
    <div className="app">
      <header className="topbar">
        <h1>
          WebSIG Lithologie <span className="muted">· Ouled Abdoun, Khouribga</span>
        </h1>
        <HealthBadge />
      </header>
      <aside className="sidebar">
        <nav className="tabs" role="tablist">
          {TABS.map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={tab === t.id}
              className={`tab ${tab === t.id ? "tab--active" : ""}`}
              onClick={() => setTab(t.id)}
            >
              {t.label}
              <small>{t.owner}</small>
            </button>
          ))}
        </nav>
        {tab === "data" && <DataPanelStub />}
        {tab === "m3" && (
          <>
            <CoregistrationPanel onCubeReady={onCube} />
            <QueueSelfTest />
          </>
        )}
        {tab === "m4" && <AnnotationPanel lastClick={lastClick} cubeJobId={cubeJobId} />}
      </aside>
      <main className="mapwrap">
        <MapCanvas onClick={(p) => (setLastClick(p), setTab("m4"))} onReady={mapReady.current} />
      </main>
    </div>
  );
}
