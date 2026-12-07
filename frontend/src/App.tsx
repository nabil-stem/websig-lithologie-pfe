import type { Map as MlMap } from "maplibre-gl";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Health } from "./api/client";
import { DataPanel } from "./features/data/DataPanel";
import { AnnotationPanel } from "./features/annotation/AnnotationPanel";
import { CoregistrationPanel } from "./features/processing/CoregistrationPanel";
import { UnmixingPanel } from "./features/unmixing/UnmixingPanel";
import { JobProgress } from "./features/processing/JobProgress";
import { useJob } from "./features/processing/useJob";
import { MapCanvas, type MapClick } from "./map/MapCanvas";
import { JobActivity } from "./features/processing/JobActivity";
import { ShortcutHelp } from "./components/ShortcutHelp";
import { digitOf, useKeydown } from "./shortcuts";

type Tab = "data" | "m3" | "m4" | "m5";

const TABS: { id: Tab; label: string; owner: string }[] = [
  { id: "data", label: "Données", owner: "PFE 1" },
  { id: "m3", label: "Recalage", owner: "M3" },
  { id: "m4", label: "Annotation", owner: "M4" },
  { id: "m5", label: "Démélange", owner: "M5" },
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

const CUBE_KEY = "websig.lastCubeJob";
const FUSED = "fused_cube.tif";

/** Shows the fused cube as a 10 m true-colour layer (S2 B04/B03/B02 = bands 3,2,1) and frames it. */
function useCubeLayer(map: MlMap | null, jobId: string | null) {
  useEffect(() => {
    if (!map || !jobId) return;
    const id = "fused-rgb";
    let alive = true;
    if (map.getLayer(id)) map.removeLayer(id);
    if (map.getSource(id)) map.removeSource(id);
    const showRaster = (name: string, bands: string) => {
      if (!alive) return;
      map.addSource(id, { type: "raster", tiles: [api.tileUrl(jobId, name, bands)], tileSize: 256 });
      map.addLayer({ id, type: "raster", source: id, paint: { "raster-opacity": 0.9 } }, "aoi-line");
      api.rasterInfo(jobId, name)
        .then((info) => {
          if (!alive) return;
          const [w, s, e, n] = info.bounds_wgs84;
          map.fitBounds([[w, s], [e, n]], { padding: 40, duration: 800 });
        })
        .catch(() => undefined);
    };
    api.jobFiles(jobId)
      .then((files) => {
        const preview = files.some((file) => file.name === "preview_rgb.tif");
        showRaster(preview ? "preview_rgb.tif" : FUSED, preview ? "1,2,3" : "3,2,1");
      })
      .catch(() => showRaster(FUSED, "3,2,1"));
    return () => {
      alive = false;
      if (map.getLayer(id)) map.removeLayer(id);
      if (map.getSource(id)) map.removeSource(id);
    };
  }, [map, jobId]);
}

export default function App() {
  const [tab, setTab] = useState<Tab>("m3");
  const [help, setHelp] = useState(false);
  const closeHelp = useCallback(() => setHelp(false), []);
  // Alt+1/2/3: tabs (physical digit keys, so AZERTY works without Shift). « ? »: shortcut help.
  useKeydown((e) => {
    const digit = digitOf(e);
    if (e.altKey && !e.ctrlKey && !e.metaKey && digit !== null && digit <= TABS.length) {
      setTab(TABS[digit - 1].id);
      return true;
    }
    if (e.key === "?" && !e.ctrlKey && !e.metaKey && !e.altKey) { setHelp(true); return true; }
  }, !help);
  const [lastClick, setLastClick] = useState<MapClick | null>(null);
  const [cubeJobId, setCubeJobId] = useState<string | null>(() => localStorage.getItem(CUBE_KEY));
  const [map, setMap] = useState<MlMap | null>(null);
  const mapReady = useRef(setMap);
  useCubeLayer(map, cubeJobId);
  const onCube = useCallback((id: string) => {
    localStorage.setItem(CUBE_KEY, id);
    setCubeJobId(id);
  }, []);
  // Couple chosen in the Données library, preselected in the Recalage panel.
  const [preselect, setPreselect] = useState<{ hsi: string; msi: string } | null>(null);
  const onUseForCoregistration = useCallback((hsi: string, msi: string) => {
    setPreselect({ hsi, msi });
    setTab("m3");
  }, []);

  return (
    <div className="app">
      <header className="topbar">
        <h1>
          WebSIG Lithologie <span className="muted">· Bassins phosphatés — Ouled Abdoun (Khouribga), Gantour (Benguerir)</span>
        </h1>
        <div className="topbar__actions">
          <JobActivity />
          <button type="button" className="btn btn--ghost btn--small" aria-keyshortcuts="Shift+?"
            onClick={() => setHelp(true)}>Raccourcis <kbd aria-hidden="true">?</kbd></button>
          {__DEV_INFO__ && <HealthBadge />}
        </div>
      </header>
      {help && <ShortcutHelp onClose={closeHelp} />}
      <aside className="sidebar">
        <nav className="tabs" role="tablist">
          {TABS.map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={tab === t.id}
              aria-keyshortcuts={`Alt+${TABS.indexOf(t) + 1}`}
              title={`Alt+${TABS.indexOf(t) + 1}`}
              className={`tab ${tab === t.id ? "tab--active" : ""}`}
              onClick={() => setTab(t.id)}
            >
              {t.label}
              {__DEV_INFO__ && <small>{t.owner}</small>}
            </button>
          ))}
        </nav>
        {/* Kept mounted while hidden: the acquisition job and map layers survive tab switches. */}
        <div hidden={tab !== "data"}>
          <DataPanel map={map} active={tab === "data"} onUseForCoregistration={onUseForCoregistration} />
        </div>
        <div hidden={tab !== "m3"}>
          <CoregistrationPanel active={tab === "m3"} onCubeReady={onCube} preselect={preselect} />
          {__DEV_INFO__ && <QueueSelfTest />}
        </div>
        <div hidden={tab !== "m4"}>
          <AnnotationPanel map={map} lastClick={lastClick} cubeJobId={cubeJobId} active={tab === "m4"} />
        </div>
        <div hidden={tab !== "m5"}>
          <UnmixingPanel map={map} cubeJobId={cubeJobId} active={tab === "m5"} />
        </div>
      </aside>
      <main className="mapwrap">
        {/* On the Données tab, map clicks belong to the ROI drawing / footprint popups: stay on the tab. */}
        <MapCanvas onClick={(p) => { if (tab !== "data") { setLastClick(p); setTab("m4"); } }} onReady={mapReady.current} />
      </main>
    </div>
  );
}
