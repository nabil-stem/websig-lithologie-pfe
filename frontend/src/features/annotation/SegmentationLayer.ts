import { useEffect } from "react";
import { Popup, type GeoJSONSource, type Map as MlMap, type MapLayerMouseEvent } from "maplibre-gl";
import type { SegmentationGeoJson, SegmentationReport } from "../../api/client";
import { formatNumber } from "./annotationUtils";
import { SEED_LAYER } from "./SeedLayer";

const SOURCE = "annotation-polygons";
const OUTLINE = "annotation-polygons-outline";

export function useSegmentationLayer(map: MlMap | null, data: SegmentationGeoJson | null,
  report: SegmentationReport | null, opacity: number, interactive: boolean) {
  useEffect(() => {
    if (!map) return;
    map.addSource(SOURCE, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    const before = map.getLayer(SEED_LAYER) ? SEED_LAYER : undefined;
    map.addLayer({ id: SOURCE, type: "fill", source: SOURCE,
      paint: { "fill-color": ["get", "color"], "fill-opacity": 0.45 } }, before);
    map.addLayer({ id: OUTLINE, type: "line", source: SOURCE,
      paint: { "line-color": ["get", "color"], "line-width": 1.5 } }, before);
    return () => {
      if (map.getLayer(OUTLINE)) map.removeLayer(OUTLINE);
      if (map.getLayer(SOURCE)) map.removeLayer(SOURCE);
      if (map.getSource(SOURCE)) map.removeSource(SOURCE);
    };
  }, [map]);

  useEffect(() => {
    if (map) (map.getSource(SOURCE) as GeoJSONSource | undefined)?.setData(data ?? { type: "FeatureCollection", features: [] });
  }, [map, data]);
  useEffect(() => {
    if (map?.getLayer(SOURCE)) map.setPaintProperty(SOURCE, "fill-opacity", opacity);
  }, [map, opacity]);
  useEffect(() => {
    if (!map || !report) return;
    const [w, s, e, n] = report.window.bounds_wgs84;
    map.fitBounds([[w, s], [e, n]], { padding: 40, duration: 800 });
  }, [map, report]);
  useEffect(() => {
    if (!map || !interactive) return;
    const popup = new Popup();
    const click = (event: MapLayerMouseEvent) => {
      const props = event.features?.[0]?.properties;
      if (!props) return;
      const sam = typeof props.mean_sam_deg === "number" ? `${formatNumber(props.mean_sam_deg, 2)}°` : "indisponible";
      popup.setLngLat(event.lngLat).setText(`${props.class} · Surface : ${formatNumber(Number(props.area_ha), 2)} ha · SAM moyen : ${sam}`).addTo(map);
    };
    map.on("click", SOURCE, click);
    return () => { map.off("click", SOURCE, click); popup.remove(); };
  }, [map, interactive]);
}
