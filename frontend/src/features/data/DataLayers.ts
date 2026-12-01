import { useEffect, useRef } from "react";
import {
  Popup,
  type GeoJSONSource,
  type LngLat,
  type Map as MlMap,
  type MapLayerMouseEvent,
  type MapMouseEvent, type MapTouchEvent,
} from "maplibre-gl";
import type { Feature, FeatureCollection, Polygon } from "geojson";
import { dataApi, type Bbox } from "../../api/client";
import { bboxCollection, polygonError, verticesPolygon, type LonLat } from "./dataUtils";
import { isPrimary, isTyping } from "../../shortcuts";

export const ROI_LAYER = "data-roi";
const ROI_FILL = "data-roi-fill";
const FOOTPRINT_SOURCE = "data-footprints";
const FOOTPRINT_FILL = "data-footprints-fill";
const PREVIEW_PREFIX = "data-preview-";
/** Rasters go under every vector layer (the AOI outline is added first, on map load). */
const RASTER_BEFORE = "aoi-line";

const EMPTY: FeatureCollection = { type: "FeatureCollection", features: [] };
const MIN_DRAG_PX = 6;
const DRAFT = "data-roi-draft";
const CLOSE_PX = 12; // a click this close to the first vertex closes the polygon

/** Saved ROI: the drawn polygon when there is one, else the search rectangle. */
const roiCollection = (bbox: Bbox | null, roi: Polygon | null): FeatureCollection =>
  roi ? { type: "FeatureCollection", features: [{ type: "Feature", geometry: roi, properties: {} }] }
    : bboxCollection(bbox);

const setVisibility = (map: MlMap, ids: string[], visible: boolean) => {
  for (const id of ids) if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", visible ? "visible" : "none");
};

function cornersToBbox(a: LngLat, b: LngLat): Bbox {
  const r = (v: number) => Math.round(v * 1e6) / 1e6;
  const clampLat = (v: number) => Math.max(-85, Math.min(85, v));
  return [
    r(Math.min(a.lng, b.lng)), r(clampLat(Math.min(a.lat, b.lat))),
    r(Math.max(a.lng, b.lng)), r(clampLat(Math.max(a.lat, b.lat))),
  ];
}

/**
 * Search rectangle `data-roi` (outline + faint fill) and its press-drag drawing mode.
 * While `drawing`: crosshair cursor, drag-pan disabled, one rectangle per activation, Échap cancels.
 */
export function useRoiLayer(map: MlMap | null, opts: {
  bbox: Bbox | null; roi: Polygon | null; visible: boolean; drawing: boolean;
  onDrawn: (bbox: Bbox) => void; onCancel: () => void;
}) {
  const { bbox, roi, visible, drawing } = opts;
  const latest = useRef(opts);
  latest.current = opts;

  useEffect(() => {
    if (!map) return;
    map.addSource(ROI_LAYER, { type: "geojson", data: EMPTY });
    map.addLayer({ id: ROI_FILL, type: "fill", source: ROI_LAYER, paint: { "fill-color": "#4fc3f7", "fill-opacity": 0.08 } });
    map.addLayer({ id: ROI_LAYER, type: "line", source: ROI_LAYER,
      paint: { "line-color": "#4fc3f7", "line-width": 2.5, "line-dasharray": [3, 1.5] } });
    return () => {
      if (map.getLayer(ROI_LAYER)) map.removeLayer(ROI_LAYER);
      if (map.getLayer(ROI_FILL)) map.removeLayer(ROI_FILL);
      if (map.getSource(ROI_LAYER)) map.removeSource(ROI_LAYER);
    };
  }, [map]);

  useEffect(() => {
    if (map) (map.getSource(ROI_LAYER) as GeoJSONSource | undefined)?.setData(roiCollection(bbox, roi));
  }, [map, bbox, roi]);

  useEffect(() => {
    if (map) setVisibility(map, [ROI_FILL, ROI_LAYER], visible);
  }, [map, visible]);

  useEffect(() => {
    if (!map || !drawing) return;
    const canvas = map.getCanvas();
    const previousCursor = canvas.style.cursor;
    canvas.style.cursor = "crosshair";
    const panWasEnabled = map.dragPan.isEnabled();
    map.dragPan.disable();
    const source = () => map.getSource(ROI_LAYER) as GeoJSONSource | undefined;
    let start: { lngLat: LngLat; x: number; y: number } | null = null;
    let current: { lngLat: LngLat; x: number; y: number } | null = null;

    const down = (e: MapMouseEvent) => {
      if (e.originalEvent.button !== 0) return;
      e.preventDefault(); // also stops box-zoom / drag-rotate for this gesture
      start = { lngLat: e.lngLat.wrap(), x: e.point.x, y: e.point.y };
      current = start;
    };
    const move = (e: MapMouseEvent) => {
      if (!start) return;
      current = { lngLat: e.lngLat.wrap(), x: e.point.x, y: e.point.y };
      source()?.setData(bboxCollection(cornersToBbox(start.lngLat, current.lngLat)));
    };
    // Listen on the document so a release outside the canvas still ends the gesture.
    const up = () => {
      if (!start || !current) return;
      const a = start, b = current;
      start = current = null;
      if (Math.abs(a.x - b.x) < MIN_DRAG_PX || Math.abs(a.y - b.y) < MIN_DRAG_PX) {
        source()?.setData(roiCollection(latest.current.bbox, latest.current.roi)); // too small: keep drawing
        return;
      }
      latest.current.onDrawn(cornersToBbox(a.lngLat, b.lngLat));
    };
    // Touch (field tablets): one finger draws; a second finger is left to pinch-zoom.
    const touchDown = (e: MapTouchEvent) => {
      if (e.points.length !== 1) return;
      e.preventDefault();
      start = { lngLat: e.lngLat.wrap(), x: e.point.x, y: e.point.y };
      current = start;
    };
    const touchMove = (e: MapTouchEvent) => {
      if (!start || e.points.length !== 1) return;
      e.preventDefault();
      current = { lngLat: e.lngLat.wrap(), x: e.point.x, y: e.point.y };
      source()?.setData(bboxCollection(cornersToBbox(start.lngLat, current.lngLat)));
    };
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      start = current = null;
      latest.current.onCancel();
    };
    map.on("mousedown", down);
    map.on("mousemove", move);
    map.on("touchstart", touchDown);
    map.on("touchmove", touchMove);
    map.on("touchend", up);
    document.addEventListener("mouseup", up);
    document.addEventListener("keydown", key);
    return () => {
      map.off("mousedown", down);
      map.off("mousemove", move);
      map.off("touchstart", touchDown);
      map.off("touchmove", touchMove);
      map.off("touchend", up);
      document.removeEventListener("mouseup", up);
      document.removeEventListener("keydown", key);
      canvas.style.cursor = previousCursor;
      if (panWasEnabled) map.dragPan.enable();
      source()?.setData(roiCollection(latest.current.bbox, latest.current.roi));
    };
  }, [map, drawing]);
}

export interface PolygonDrawControls { finish: () => void; undo: () => void }


/**
 * Polygon ROI drawing: each click (or tap) adds a vertex; dragging still pans the map.
 * Closes on a click on the first vertex, a double-click, Entrée or Échap (Échap cancels while there
 * are fewer than 3 vertices); Ctrl+Z / Retour arrière removes the last vertex, Suppr cancels. `onProgress` reports the vertex count and why the ring cannot close yet.
 */
export function usePolygonDraw(map: MlMap | null, opts: {
  drawing: boolean; onDrawn: (roi: Polygon) => void; onCancel: () => void;
  onProgress: (vertices: number, error: string | null) => void;
}): PolygonDrawControls {
  const { drawing } = opts;
  const latest = useRef(opts);
  latest.current = opts;
  const session = useRef<PolygonDrawControls>({ finish: () => {}, undo: () => {} });
  // Stable object whose methods always reach the current drawing session.
  const stable = useRef<PolygonDrawControls>({
    finish: () => session.current.finish(), undo: () => session.current.undo() });

  useEffect(() => {
    if (!map) return;
    map.addSource(DRAFT, { type: "geojson", data: EMPTY });
    map.addLayer({ id: `${DRAFT}-fill`, type: "fill", source: DRAFT, filter: ["==", ["geometry-type"], "Polygon"],
      paint: { "fill-color": "#4fc3f7", "fill-opacity": 0.12 } });
    map.addLayer({ id: `${DRAFT}-line`, type: "line", source: DRAFT, filter: ["==", ["geometry-type"], "LineString"],
      paint: { "line-color": "#4fc3f7", "line-width": 2.5 } });
    map.addLayer({ id: `${DRAFT}-vertex`, type: "circle", source: DRAFT, filter: ["==", ["geometry-type"], "Point"],
      paint: { "circle-radius": ["case", ["get", "first"], 7, 4.5], "circle-color": "#ffffff",
        "circle-stroke-color": "#0277bd", "circle-stroke-width": 2 } });
    return () => {
      for (const id of [`${DRAFT}-vertex`, `${DRAFT}-line`, `${DRAFT}-fill`]) if (map.getLayer(id)) map.removeLayer(id);
      if (map.getSource(DRAFT)) map.removeSource(DRAFT);
    };
  }, [map]);

  useEffect(() => {
    if (!map || !drawing) return;
    const canvas = map.getCanvas();
    const previousCursor = canvas.style.cursor;
    canvas.style.cursor = "crosshair";
    const zoomWasEnabled = map.doubleClickZoom.isEnabled();
    map.doubleClickZoom.disable();
    let vertices: LonLat[] = [];
    let hover: LonLat | null = null;

    const render = () => {
      const line = hover ? [...vertices, hover] : vertices;
      const features: Feature[] = vertices.map((c, i) => ({
        type: "Feature", geometry: { type: "Point", coordinates: c }, properties: { first: i === 0 } }));
      if (line.length >= 2) features.push({ type: "Feature", properties: {},
        geometry: { type: "LineString", coordinates: line.length >= 3 ? [...line, line[0]] : line } });
      if (line.length >= 3) features.push({ type: "Feature", properties: {}, geometry: verticesPolygon(line) });
      (map.getSource(DRAFT) as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features });
    };
    const report = (error: string | null = null) => latest.current.onProgress(vertices.length, error);
    const finish = () => {
      const error = polygonError(vertices);
      if (error) report(error);
      else latest.current.onDrawn(verticesPolygon(vertices));
    };
    const undo = () => {
      vertices = vertices.slice(0, -1);
      render();
      report();
    };
    session.current = { finish, undo };
    const distancePx = (a: LonLat, x: number, y: number) => {
      const p = map.project(a);
      return Math.hypot(p.x - x, p.y - y);
    };

    const click = (e: MapMouseEvent) => {
      if (vertices.length >= 3 && distancePx(vertices[0], e.point.x, e.point.y) <= CLOSE_PX) {
        finish();
        return;
      }
      const c = e.lngLat.wrap();
      vertices = [...vertices, [c.lng, Math.max(-85, Math.min(85, c.lat))]];
      render();
      report();
    };
    // A double-click is click, click, dblclick: drop the duplicate vertex, then close.
    const dblclick = (e: MapMouseEvent) => {
      e.preventDefault();
      const n = vertices.length;
      if (n >= 2 && distancePx(vertices[n - 2], e.point.x, e.point.y) <= MIN_DRAG_PX) vertices = vertices.slice(0, -1);
      render();
      finish();
    };
    const move = (e: MapMouseEvent) => {
      if (!vertices.length) return;
      const c = e.lngLat.wrap();
      hover = [c.lng, c.lat];
      render();
    };
    const out = () => {
      hover = null;
      render();
    };
    const key = (e: KeyboardEvent) => {
      if (isTyping(e.target)) return;
      const undoKey = e.key === "Backspace" || (isPrimary(e) && e.key.toLowerCase() === "z");
      if (e.key === "Escape") {
        e.preventDefault();
        // Escape finishes the ring (the quick way out); with nothing to close it cancels.
        if (vertices.length >= 3) finish(); else latest.current.onCancel();
      } else if (e.key === "Enter") { e.preventDefault(); finish(); }
      else if (undoKey) { e.preventDefault(); undo(); }
      else if (e.key === "Delete") { e.preventDefault(); latest.current.onCancel(); }
    };
    map.on("click", click);
    map.on("dblclick", dblclick);
    map.on("mousemove", move);
    map.on("mouseout", out);
    document.addEventListener("keydown", key);
    report();
    return () => {
      map.off("click", click);
      map.off("dblclick", dblclick);
      map.off("mousemove", move);
      map.off("mouseout", out);
      document.removeEventListener("keydown", key);
      canvas.style.cursor = previousCursor;
      if (zoomWasEnabled) map.doubleClickZoom.enable();
      session.current = { finish: () => {}, undo: () => {} };
      (map.getSource(DRAFT) as GeoJSONSource | undefined)?.setData(EMPTY);
    };
  }, [map, drawing]);

  return stable.current;
}

export interface FootprintProps { sensor: "EMIT" | "SENTINEL2"; label: string }
export type FootprintCollection = FeatureCollection<Polygon, FootprintProps>;

/** EMIT (orange) and Sentinel-2 (blue) footprints; click shows the granule (plain text popup). */
export function useFootprintLayer(map: MlMap | null, data: FootprintCollection, visible: boolean) {
  useEffect(() => {
    if (!map) return;
    map.addSource(FOOTPRINT_SOURCE, { type: "geojson", data: EMPTY });
    map.addLayer({ id: FOOTPRINT_FILL, type: "fill", source: FOOTPRINT_SOURCE,
      paint: { "fill-color": ["match", ["get", "sensor"], "EMIT", "#e0a73a", "#5b9cf5"], "fill-opacity": 0.12 } });
    map.addLayer({ id: FOOTPRINT_SOURCE, type: "line", source: FOOTPRINT_SOURCE,
      paint: { "line-color": ["match", ["get", "sensor"], "EMIT", "#e0a73a", "#5b9cf5"], "line-width": 2 } });
    return () => {
      if (map.getLayer(FOOTPRINT_SOURCE)) map.removeLayer(FOOTPRINT_SOURCE);
      if (map.getLayer(FOOTPRINT_FILL)) map.removeLayer(FOOTPRINT_FILL);
      if (map.getSource(FOOTPRINT_SOURCE)) map.removeSource(FOOTPRINT_SOURCE);
    };
  }, [map]);

  useEffect(() => {
    if (map) (map.getSource(FOOTPRINT_SOURCE) as GeoJSONSource | undefined)?.setData(data);
  }, [map, data]);

  useEffect(() => {
    if (!map) return;
    setVisibility(map, [FOOTPRINT_FILL, FOOTPRINT_SOURCE], visible);
    if (!visible) return;
    const popup = new Popup({ maxWidth: "320px" });
    const click = (e: MapLayerMouseEvent) => {
      const labels = (e.features ?? []).map((f) => String(f.properties?.label ?? "")).filter(Boolean);
      if (labels.length) popup.setLngLat(e.lngLat).setText([...new Set(labels)].join(" | ")).addTo(map);
    };
    map.on("click", FOOTPRINT_FILL, click);
    return () => {
      map.off("click", FOOTPRINT_FILL, click);
      popup.remove();
    };
  }, [map, visible]);
}

export interface ScenePreview { sceneId: string; bands: string; bounds: Bbox }

/** One raster layer per previewed scene (`/api/data/scenes/{id}/tiles`), kept in sync with `previews`. */
export function useScenePreviews(map: MlMap | null, previews: ScenePreview[], visible: boolean) {
  const added = useRef(new Set<string>());

  useEffect(() => {
    if (!map) return;
    const ids = added.current;
    return () => {
      for (const id of ids) {
        if (map.getLayer(id)) map.removeLayer(id);
        if (map.getSource(id)) map.removeSource(id);
      }
      ids.clear();
    };
  }, [map]);

  useEffect(() => {
    if (!map) return;
    const wanted = new Map(previews.map((p) => [PREVIEW_PREFIX + p.sceneId, p]));
    for (const id of added.current) { // deleting the current entry while iterating a Set is safe
      if (wanted.has(id)) continue;
      if (map.getLayer(id)) map.removeLayer(id);
      if (map.getSource(id)) map.removeSource(id);
      added.current.delete(id);
    }
    for (const [id, p] of wanted) {
      if (added.current.has(id)) continue;
      map.addSource(id, { type: "raster", tiles: [dataApi.sceneTileUrl(p.sceneId, p.bands)], tileSize: 256, bounds: p.bounds });
      map.addLayer({ id, type: "raster", source: id, paint: { "raster-opacity": 0.9 } },
        map.getLayer(RASTER_BEFORE) ? RASTER_BEFORE : undefined);
      added.current.add(id);
    }
    setVisibility(map, [...added.current], visible);
  }, [map, previews, visible]);
}
