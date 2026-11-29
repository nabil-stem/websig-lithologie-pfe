import { useEffect, useMemo } from "react";
import { Popup, type GeoJSONSource, type Map as MlMap, type MapLayerMouseEvent } from "maplibre-gl";
import type { FeatureCollection, Point } from "geojson";
import type { LithologyPreset, Seed } from "../../api/client";
import { classColor } from "./annotationUtils";

export const SEED_LAYER = "annotation-seeds";

export function useSeedLayer(map: MlMap | null, seeds: Seed[], presets: LithologyPreset[], placing: boolean) {
  const data = useMemo<FeatureCollection<Point>>(() => ({
    type: "FeatureCollection",
    features: seeds.map((s) => ({ type: "Feature", geometry: { type: "Point", coordinates: [s.lon, s.lat] },
      properties: { id: s.id || "Sans identifiant", class_name: s.class_name, color: classColor(s.class_name, presets) } })),
  }), [seeds, presets]);

  useEffect(() => {
    if (!map) return;
    map.addSource(SEED_LAYER, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    map.addLayer({ id: SEED_LAYER, type: "circle", source: SEED_LAYER,
      paint: { "circle-radius": 6, "circle-color": ["get", "color"], "circle-stroke-color": "#ffffff", "circle-stroke-width": 2 } });
    const popup = new Popup({ closeButton: false, closeOnClick: false });
    const hover = (e: MapLayerMouseEvent) => {
      const props = e.features?.[0]?.properties;
      if (props) popup.setLngLat(e.lngLat).setText(`${props.class_name} · ${props.id}`).addTo(map);
    };
    const leave = () => popup.remove();
    map.on("mousemove", SEED_LAYER, hover);
    map.on("mouseleave", SEED_LAYER, leave);
    return () => {
      popup.remove();
      map.off("mousemove", SEED_LAYER, hover);
      map.off("mouseleave", SEED_LAYER, leave);
      if (map.getLayer(SEED_LAYER)) map.removeLayer(SEED_LAYER);
      if (map.getSource(SEED_LAYER)) map.removeSource(SEED_LAYER);
    };
  }, [map]);

  useEffect(() => {
    if (map) (map.getSource(SEED_LAYER) as GeoJSONSource | undefined)?.setData(data);
  }, [map, data]);

  useEffect(() => {
    if (!map || !placing) return;
    const canvas = map.getCanvas();
    const previous = canvas.style.cursor;
    canvas.style.cursor = "crosshair";
    return () => { canvas.style.cursor = previous; };
  }, [map, placing]);
}
