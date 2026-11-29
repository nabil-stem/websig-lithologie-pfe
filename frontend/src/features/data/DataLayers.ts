import { useEffect, useRef } from "react";
import {
  Popup,
  type GeoJSONSource,
  type LngLat,
  type Map as MlMap,
  type MapLayerMouseEvent,
  type MapMouseEvent, type MapTouchEvent,
} from "maplibre-gl";
import type { FeatureCollection, Polygon } from "geojson";
import { dataApi, type Bbox } from "../../api/client";
import { bboxCollection } from "./dataUtils";

export const ROI_LAYER = "data-roi";
const ROI_FILL = "data-roi-fill";
const FOOTPRINT_SOURCE = "data-footprints";
const FOOTPRINT_FILL = "data-footprints-fill";
const PREVIEW_PREFIX = "data-preview-";
/** Rasters go under every vector layer (the AOI outline is added first, on map load). */
const RASTER_BEFORE = "aoi-line";

const EMPTY: FeatureCollection = { type: "FeatureCollection", features: [] };
const MIN_DRAG_PX = 6;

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
  bbox: Bbox | null; visible: boolean; drawing: boolean; onDrawn: (bbox: Bbox) => void; onCancel: () => void;
}) {
  const { bbox, visible, drawing } = opts;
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
    if (map) (map.getSource(ROI_LAYER) as GeoJSONSource | undefined)?.setData(bboxCollection(bbox));
  }, [map, bbox]);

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
        source()?.setData(bboxCollection(latest.current.bbox)); // too small: keep drawing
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
      source()?.setData(bboxCollection(latest.current.bbox));
    };
  }, [map, drawing]);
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
