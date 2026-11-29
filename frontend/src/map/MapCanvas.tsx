import {
  Map as MlMap,
  type MapMouseEvent,
  NavigationControl,
  ScaleControl,
  type StyleSpecification,
} from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useRef } from "react";

const KHOURIBGA_CENTER: [number, number] = [-6.75, 32.78];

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
      tiles: [
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      ],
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

export interface MapClick {
  lon: number;
  lat: number;
}

/** Shared MapLibre canvas. Feature panels add their own sources/layers via `onReady`. */
export function MapCanvas({
  onClick,
  onReady,
}: {
  onClick?: (p: MapClick) => void;
  onReady?: (map: MlMap) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const clickRef = useRef(onClick);
  clickRef.current = onClick;

  useEffect(() => {
    if (!container.current) return;
    const map = new MlMap({
      container: container.current,
      style: BASE_STYLE,
      center: KHOURIBGA_CENTER,
      zoom: 10,
    });
    map.addControl(new NavigationControl({ visualizePitch: false }), "top-right");
    map.addControl(new ScaleControl({ unit: "metric" }), "bottom-left");

    map.on("load", () => {
      map.addSource("aoi", { type: "geojson", data: "/aoi-khouribga.geojson" });
      map.addLayer({
        id: "aoi-line",
        type: "line",
        source: "aoi",
        paint: { "line-color": "#f5c542", "line-width": 2, "line-dasharray": [2, 1] },
      });
      onReady?.(map);
    });
    map.on("click", (e: MapMouseEvent) => clickRef.current?.({ lon: e.lngLat.lng, lat: e.lngLat.lat }));
    return () => map.remove();
    // onReady is intentionally read once at creation.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return <div ref={container} className="map" />;
}
