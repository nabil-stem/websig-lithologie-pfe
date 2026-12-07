import type { Map as MlMap } from "maplibre-gl";
import type { Feature, FeatureCollection, Polygon } from "geojson";
import { ApiError, type Bbox, type SceneSummary } from "../../api/client";

export const fmt = (value: number, decimals = 0) =>
  value.toLocaleString("fr-FR", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });

export const fmtPct = (value: number | null | undefined) =>
  typeof value === "number" && Number.isFinite(value) ? `${fmt(value, 0)} %` : "n.d.";

export const fmtBytes = (value: number | null | undefined) =>
  typeof value === "number" && value > 0 ? `${fmt(value / 1e6, value < 1e8 ? 1 : 0)} Mo` : "taille inconnue";

/** "27/11/2023 14:00 UTC" — catalogue datetimes are UTC. */
export function fmtDateTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${d.toLocaleString("fr-FR", {
    timeZone: "UTC", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
  })} UTC`;
}

export const fmtDate = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso.slice(0, 10)
    : d.toLocaleDateString("fr-FR", { timeZone: "UTC", day: "2-digit", month: "2-digit", year: "numeric" });
};

/** UTC calendar day "YYYY-MM-DD" (same-day hsi + msi couples). */
export const utcDay = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso.slice(0, 10) : d.toISOString().slice(0, 10);
};

export const fmtBbox = (b: Bbox) => b.map((v) => v.toFixed(4)).join(", ");

/** Approximate size of a lon/lat box (spherical, good enough for a few tens of km). */
export function bboxSizeKm(b: Bbox): { width_km: number; height_km: number; area_km2: number } {
  const [w, s, e, n] = b;
  const midLat = ((s + n) / 2) * (Math.PI / 180);
  const width_km = Math.abs(e - w) * 111.32 * Math.cos(midLat);
  const height_km = Math.abs(n - s) * 110.57;
  return { width_km, height_km, area_km2: width_km * height_km };
}

export const bboxPolygon = (b: Bbox): Polygon => {
  const [w, s, e, n] = b;
  return { type: "Polygon", coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] };
};

export const bboxCollection = (b: Bbox | null): FeatureCollection<Polygon> => ({
  type: "FeatureCollection",
  features: b ? [{ type: "Feature", geometry: bboxPolygon(b), properties: {} }] : [],
});

export const sameBbox = (a: Bbox | null, b: Bbox | null) =>
  !!a && !!b && a.every((v, i) => Math.abs(v - b[i]) < 1e-9);

export function fitBbox(map: MlMap, b: Bbox) {
  map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 40, duration: 800 });
}

export function featuresBbox(features: Feature<Polygon>[]): Bbox | null {
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  for (const f of features) {
    for (const ring of f.geometry.coordinates) {
      for (const [x, y] of ring) {
        w = Math.min(w, x); e = Math.max(e, x); s = Math.min(s, y); n = Math.max(n, y);
      }
    }
  }
  return Number.isFinite(w) ? [w, s, e, n] : null;
}

/** Slug accepted in scene ids (same charset as `SceneProduct.scene_id`). */
export const LABEL_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;

export const compactDate = (iso: string) => utcDay(iso).replaceAll("-", "");

/** Three 1-based band indexes for an RGB preview: nearest good band to each target wavelength. */
export function rgbBands(scene: SceneSummary): string {
  const targets = scene.kind === "hsi" ? [650, 550, 470] : [665, 560, 490];
  const usable = scene.bands.filter((b) => b.good);
  const pool = usable.length >= 3 ? usable : scene.bands;
  if (pool.length < 3) return scene.kind === "msi" ? "3,2,1" : "1,1,1";
  return targets
    .map((t) => pool.reduce((best, b) => (Math.abs(b.wavelength_nm - t) < Math.abs(best.wavelength_nm - t) ? b : best)).index)
    .join(",");
}

/** French, human-readable message for an API failure. Never shows tracebacks or JSON. */
export function dataError(error: unknown, fallback: string): string {
  if (error instanceof DOMException && error.name === "AbortError") return "Requête annulée.";
  if (error instanceof ApiError) {
    const readable = error.message && error.message.length < 600 && !/Traceback|[{}]|<html/i.test(error.message);
    if (error.status === 502 || error.status === 503 || error.status === 504) {
      return `Catalogue distant indisponible${readable ? ` : ${error.message}` : "."} Réessayez dans quelques minutes.`;
    }
    // FastAPI validation errors (detail = array) fall back to the HTTP status text: not user-facing.
    const generic = /^(Unprocessable|Bad Request|Not Found|Method Not Allowed|Internal Server Error)/i;
    if (error.status < 500 && readable && !generic.test(error.message)) return error.message;
    if (error.status === 404) return `${fallback} (ressource introuvable).`;
    if (error.status >= 500) return `${fallback} (erreur serveur ${error.status}).`;
    return fallback;
  }
  if (error instanceof TypeError) return "Service indisponible. Vérifiez votre connexion et réessayez.";
  return fallback;
}

// ---- Polygon ROI (spec M1/M2: polygon drawn on the map, strict clipping server-side) ----

export type LonLat = [number, number];
/** Same limit as the API (`geocore.io.clip.MAX_VERTICES`). */
export const MAX_ROI_VERTICES = 500;

/** Closed GeoJSON ring from the drawn vertices (coordinates rounded to 1e-6°, ≈ 0.1 m). */
export function verticesPolygon(vertices: LonLat[]): Polygon {
  const r = (v: number) => Math.round(v * 1e6) / 1e6;
  const ring = vertices.map(([x, y]) => [r(x), r(y)] as LonLat);
  return { type: "Polygon", coordinates: [[...ring, ring[0]]] };
}

export function polygonBbox(p: Polygon): Bbox {
  return featuresBbox([{ type: "Feature", geometry: p, properties: {} }]) as Bbox;
}

const cross = (o: LonLat, a: LonLat, b: LonLat) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
function segmentsCross(a: LonLat, b: LonLat, c: LonLat, d: LonLat): boolean {
  const d1 = cross(c, d, a), d2 = cross(c, d, b), d3 = cross(a, b, c), d4 = cross(a, b, d);
  return ((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0));
}

/** True when two non-adjacent edges of the closed ring cross (the API rejects such polygons). */
export function selfIntersects(vertices: LonLat[]): boolean {
  const n = vertices.length;
  for (let i = 0; i < n; i++) {
    for (let j = i + 2; j < n; j++) {
      if (i === 0 && j === n - 1) continue; // edges sharing the closing vertex
      if (segmentsCross(vertices[i], vertices[(i + 1) % n], vertices[j], vertices[(j + 1) % n])) return true;
    }
  }
  return false;
}

/** Approximate area (km²) of a small lon/lat ring: shoelace on a local equirectangular projection. */
export function polygonAreaKm2(p: Polygon): number {
  const ring = p.coordinates[0];
  const midLat = (ring.reduce((s, c) => s + c[1], 0) / ring.length) * (Math.PI / 180);
  const kx = 111.32 * Math.cos(midLat), ky = 110.57;
  let twice = 0;
  for (let i = 0; i < ring.length - 1; i++) {
    twice += ring[i][0] * kx * ring[i + 1][1] * ky - ring[i + 1][0] * kx * ring[i][1] * ky;
  }
  return Math.abs(twice) / 2;
}

/** Why the drawn vertices cannot close into a valid ROI, or null when they can. */
export function polygonError(vertices: LonLat[]): string | null {
  if (vertices.length < 3) return "Au moins 3 sommets sont nécessaires.";
  if (vertices.length > MAX_ROI_VERTICES) return `${MAX_ROI_VERTICES} sommets au maximum.`;
  if (selfIntersects(vertices)) return "Le contour se recoupe : corrigez le dernier sommet (Retour arrière).";
  if (polygonAreaKm2(verticesPolygon(vertices)) < 0.01) return "Polygone trop petit (moins de 1 ha).";
  return null;
}
