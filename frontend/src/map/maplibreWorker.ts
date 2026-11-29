// MapLibre 6 loads its Web Worker from a separate module file. Without this, the production bundle
// requests a non-existent `assets/maplibre-gl-worker.mjs` and EVERY GeoJSON layer (AOI, seeds,
// polygons) silently fails to render while raster tiles still work (found by E2E screenshots).
// `?url` makes Vite emit the worker file and return its hashed URL. Must run before any `new Map`.
import { setWorkerUrl } from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";

setWorkerUrl(workerUrl);
