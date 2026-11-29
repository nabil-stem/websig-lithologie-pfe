import { Map as MlMap, type RasterTileSource, type StyleSpecification } from "maplibre-gl";
import { useEffect, useRef, useState, type PointerEvent } from "react";
import { createPortal } from "react-dom";
import { api } from "../../api/client";

// Same satellite basemap pattern as map/MapCanvas.tsx.
const BASE_STYLE: StyleSpecification = {
  version: 8,
  sources: {
    osm: {
      type: "raster",
      tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
      tileSize: 256,
      attribution: "© OpenStreetMap contributors",
      maxzoom: 19,
    },
    imagery: {
      type: "raster",
      tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"],
      tileSize: 256,
      attribution: "Imagery © Esri",
      maxzoom: 18,
    },
  },
  layers: [
    { id: "imagery", type: "raster", source: "imagery" },
    { id: "osm", type: "raster", source: "osm", layout: { visibility: "none" } },
  ],
};

const RASTERS = {
  reference: { name: "reference_60m.tif", label: "Sentinel-2 (réf.)" },
  before: { name: "moving_60m.tif", label: "EMIT avant" },
  after: { name: "corrected_60m.tif", label: "EMIT après" },
};
const PAIRS = [
  { label: "Référence S2 ↔ EMIT avant", left: RASTERS.reference, right: RASTERS.before },
  { label: "Référence S2 ↔ EMIT après", left: RASTERS.reference, right: RASTERS.after },
  { label: "EMIT avant ↔ EMIT après", left: RASTERS.before, right: RASTERS.after },
];
const LAYER_ID = "comparison-raster";

function setRaster(map: MlMap, jobId: string, name: string, opacity: number) {
  const tiles = [api.tileUrl(jobId, name, "1")];
  const source = map.getSource(LAYER_ID) as RasterTileSource | undefined;
  if (source) {
    source.setTiles(tiles);
  } else {
    map.addSource(LAYER_ID, { type: "raster", tiles, tileSize: 256 });
    map.addLayer({
      id: LAYER_ID,
      type: "raster",
      source: LAYER_ID,
      paint: { "raster-opacity": opacity, "raster-fade-duration": 0 },
    });
  }
}

/** Mounted only while open: closing releases both WebGL maps and their listeners. */
export function BeforeAfterComparator({ jobId, onClose }: { jobId: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const viewport = useRef<HTMLDivElement>(null);
  const leftContainer = useRef<HTMLDivElement>(null);
  const rightContainer = useRef<HTMLDivElement>(null);
  const maps = useRef<MlMap[]>([]);
  const [pairIndex, setPairIndex] = useState(0);
  const [position, setPosition] = useState(50);
  const [opacity, setOpacity] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const pair = PAIRS[pairIndex];
  const settings = useRef({ pair, opacity });
  settings.current = { pair, opacity };

  useEffect(() => {
    const element = dialog.current;
    const previousFocus = document.activeElement;
    element?.showModal();
    return () => {
      element?.close();
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected) previousFocus.focus();
    };
  }, []);

  useEffect(() => {
    if (!leftContainer.current || !rightContainer.current) return;
    let alive = true;
    let syncing = false;
    const created: MlMap[] = [];
    const sync = (source: MlMap, target: MlMap) => {
      if (syncing) return;
      // jumpTo emits move synchronously; the guard suppresses the reciprocal event.
      syncing = true;
      try {
        target.jumpTo({
          center: source.getCenter(),
          zoom: source.getZoom(),
          bearing: source.getBearing(),
          pitch: source.getPitch(),
          roll: source.getRoll(),
        });
      } finally {
        syncing = false;
      }
    };
    try {
      for (const [index, container] of [leftContainer.current, rightContainer.current].entries()) {
        const map = new MlMap({
          container,
          style: BASE_STYLE,
          center: [-6.75, 32.78],
          zoom: 10,
          attributionControl: index === 0 ? false : { compact: true },
        });
        created.push(map);
        map.on("load", () => {
          const { pair: currentPair, opacity: currentOpacity } = settings.current;
          setRaster(map, jobId, (index === 0 ? currentPair.left : currentPair.right).name, currentOpacity);
        });
        // Only our own raster counts: a missing external basemap tile must not raise a false alarm.
        map.on("error", (event) => {
          const sourceId = (event as { sourceId?: string }).sourceId;
          if (alive && sourceId === LAYER_ID) setError("Certaines tuiles n’ont pas pu être chargées.");
        });
      }
      const [left, right] = created;
      left.on("move", () => sync(left, right));
      right.on("move", () => sync(right, left));
      maps.current = created;
      api.rasterInfo(jobId, RASTERS.reference.name)
        .then((info) => {
          if (!alive) return;
          const [w, s, e, n] = info.bounds_wgs84;
          left.fitBounds([[w, s], [e, n]], { padding: 40, duration: 0 });
        })
        .catch(() => {
          if (alive) setError("Impossible de charger l’emprise du raster pour cadrer les cartes.");
        });
    } catch {
      setError("Impossible d’initialiser les cartes. Vérifiez la disponibilité de WebGL.");
    }
    const observer = new ResizeObserver(() => created.forEach((map) => map.resize()));
    if (viewport.current) observer.observe(viewport.current);
    return () => {
      alive = false;
      observer.disconnect();
      maps.current = [];
      created.forEach((map) => map.remove());
    };
  }, [jobId]);

  useEffect(() => {
    maps.current.forEach((map, index) => {
      if (map.getSource(LAYER_ID)) {
        setRaster(map, jobId, (index === 0 ? pair.left : pair.right).name, settings.current.opacity);
      }
    });
  }, [jobId, pair]);

  useEffect(() => {
    maps.current.forEach((map) => {
      if (map.getLayer(LAYER_ID)) map.setPaintProperty(LAYER_ID, "raster-opacity", opacity);
    });
  }, [opacity]);

  const moveDivider = (event: PointerEvent<HTMLDivElement>) => {
    const rect = viewport.current?.getBoundingClientRect();
    if (rect && rect.width > 0) {
      setPosition(Math.min(100, Math.max(0, ((event.clientX - rect.left) / rect.width) * 100)));
    }
  };

  return createPortal(
    <dialog
      ref={dialog}
      className="comparator"
      aria-labelledby="comparator-title"
      aria-describedby="comparator-caption"
      onCancel={(event) => { event.preventDefault(); onClose(); }}
    >
      <header className="comparator__header">
        <h2 id="comparator-title">Comparer avant / après</h2>
        <button className="btn btn--ghost" onClick={onClose}>Fermer</button>
      </header>
      <div className="comparator__toolbar">
        <div className="comparator__pairs" role="group" aria-label="Paire de rasters">
          {PAIRS.map((item, index) => (
            <button
              key={item.label}
              className={`btn btn--ghost ${index === pairIndex ? "comparator__pair--active" : ""}`}
              aria-pressed={index === pairIndex}
              onClick={() => setPairIndex(index)}
            >
              {item.label}
            </button>
          ))}
        </div>
        <label className="field comparator__opacity">
          Opacité des rasters : {Math.round(opacity * 100)} %
          <input type="range" min={0} max={1} step={0.05} value={opacity}
            onChange={(event) => setOpacity(Number(event.target.value))} />
        </label>
      </div>
      <div ref={viewport} className="comparator__viewport">
        <div ref={rightContainer} className="comparator__map" aria-label={`Carte droite : ${pair.right.label}`} />
        <div ref={leftContainer} className="comparator__map comparator__map--left"
          style={{ clipPath: `inset(0 ${100 - position}% 0 0)` }} aria-label={`Carte gauche : ${pair.left.label}`} />
        <span className="comparator__label comparator__label--left">{pair.left.label}</span>
        <span className="comparator__label comparator__label--right">{pair.right.label}</span>
        <div
          className="comparator__divider"
          style={{ left: `${position}%` }}
          role="slider"
          tabIndex={0}
          aria-label="Position du séparateur"
          aria-orientation="horizontal"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(position)}
          aria-valuetext={`${Math.round(position)} % de la carte gauche`}
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            event.preventDefault();
            event.currentTarget.focus();
            event.currentTarget.setPointerCapture(event.pointerId);
            moveDivider(event);
          }}
          onPointerMove={(event) => {
            if (event.currentTarget.hasPointerCapture(event.pointerId)) moveDivider(event);
          }}
          onPointerUp={(event) => {
            if (event.currentTarget.hasPointerCapture(event.pointerId)) {
              moveDivider(event);
              event.currentTarget.releasePointerCapture(event.pointerId);
            }
          }}
          onKeyDown={(event) => {
            const step = event.shiftKey ? 10 : 1;
            if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
              event.preventDefault();
              setPosition((value) => Math.min(100, Math.max(0, value + (event.key === "ArrowLeft" ? -step : step))));
            } else if (event.key === "Home" || event.key === "End") {
              event.preventDefault();
              setPosition(event.key === "Home" ? 0 : 100);
            }
          }}
        >
          <span aria-hidden="true">↔</span>
        </div>
        {error && <p className="comparator__error" role="alert">{error}</p>}
      </div>
      <p id="comparator-caption" className="comparator__caption">
        Les routes et gradins des carrières doivent se superposer ; un décalage résiduel &lt; 1 pixel (60 m) est attendu.
      </p>
    </dialog>,
    document.body,
  );
}
