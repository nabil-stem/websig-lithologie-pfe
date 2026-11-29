# T-010 — PFE 1 UI: « Données » tab (search area, recommended EMIT × Sentinel-2 pairs, acquisition, scene library)

- **Assignee:** Codex B — reviewed by Claude. Backend routes are built IN PARALLEL by Claude against this contract;
  Codex A writes the backend library. **Edit only `frontend/`** (see list).
- **Status:** in progress

## User
OCP / EMINES geologist or engineer preparing data for Khouribga (Ouled Abdoun) and **Benguerir (Gantour)**:
picks a site or draws a rectangle, a period and a cloud limit, reviews *recommended pairs* (an EMIT hyperspectral
granule + same-day/near-day Sentinel-2), launches the acquisition + preparation as a background job, watches
progress (download Mo, bands), then sees the prepared scenes on the map and sends them to the Recalage tab.

## Files allowed to change
- `frontend/src/features/data/*` (replace the stub `DataPanelStub.tsx` by a real `DataPanel.tsx` + components)
- `frontend/src/api/client.ts` — append only (types + calls below)
- `frontend/src/App.tsx` — swap `DataPanelStub` for `DataPanel` (pass `map`), and add a way for the Recalage panel to
  receive a chosen pair: keep it minimal (e.g. a `preselect` state passed to `CoregistrationPanel` as optional props
  `initialHsi` / `initialMsi`; you may add those two optional props to `CoregistrationPanel.tsx` and use them to set
  the initial select values).
- `frontend/src/styles.css` — append only

## API contract (base `/api/data`)
```ts
export interface Site { id: string; name: string; basin: string; bbox: [number, number, number, number]; note?: string }
// GET /sites → Site[]   (khouribga, khouribga-center, benguerir, benguerir-center …)
export interface CredentialsStatus { earthdata: "token" | "netrc" | "missing" }   // GET /credentials/status
export interface SearchRequest { bbox: [number, number, number, number]; date_from: string; date_to: string;  // YYYY-MM-DD
  max_cloud: number; sensors: ("EMIT" | "SENTINEL2")[]; max_pair_gap_days: number }
export interface EmitGranule { id: string; datetime: string; cloud_cover: number | null; coverage_pct: number;
  footprint: GeoJSON.Polygon; size_bytes: number | null; requires_auth: true }
export interface S2Item { id: string; datetime: string; cloud_cover: number | null; coverage_pct: number;
  footprint: GeoJSON.Polygon; mgrs: string; requires_auth: false }
export interface ScenePair { emit_id: string; s2_ids: string[]; gap_hours: number; emit_cloud: number | null;
  s2_cloud_max: number | null; coverage_pct: number; score: number }
export interface SearchResponse { emit: EmitGranule[]; sentinel2: S2Item[]; pairs: ScenePair[] }
// POST /search (SearchRequest) → SearchResponse   (may take 5–20 s; show a spinner; 502 { detail } if a catalogue is down)
export interface AcquireRequest { label: string;              // short slug used in scene ids, e.g. "benguerir-center"
  bbox: [number, number, number, number]; emit_id?: string | null; s2_ids: string[] }
// POST /acquire (AcquireRequest) → 202 JobAccepted ; progress with existing useJob / JobProgress
//   job.result = { scenes: string[] }   (scene ids written to data/interim)
//   422 { detail } e.g. EMIT requested but credentials missing (detail explains how to configure — show it)
// GET /scenes → SceneSummary[] (existing type; manifests now also carry roi_geojson)
// DELETE /scenes/{id} → 204
// GET /scenes/{id}/info → { bounds_wgs84: [w,s,e,n]; count: number; descriptions: string[] }
// GET /scenes/{id}/tiles/{z}/{x}/{y}.png?bands=… → PNG (msi: bands "3,2,1" = B04,B03,B02 true colour;
//      hsi: pick 3 bands near 650/550/470 nm from the manifest wavelengths, 1-based indexes)
```

## UI requirements (French)
1. **Zone** : site select (from `/sites`, grouped by basin) that fills the bbox and fits the map, OR « Dessiner une
   emprise » : press-drag a rectangle on the map (disable map drag-pan while drawing, Échap cancels), shown as an
   outlined layer `data-roi`. Display the bbox (4 decimals) and its approximate size in km.
2. **Période** (two date inputs, default 2022-08-01 → 2023-12-31), **nuages max** slider (0–100, default 20),
   capteurs checkboxes (EMIT, Sentinel-2), écart max (jours, default 3). « Rechercher ».
3. **Résultats** : first « Paires recommandées » (cards: date EMIT, écart en heures, nuages EMIT / S2, couverture %,
   tuiles S2 MGRS), each with « Afficher » (draws EMIT + S2 footprints on the map) and « Acquérir et préparer ».
   Then collapsible raw lists (EMIT, Sentinel-2). Empty state with advice (élargir la période / les nuages).
4. **Identifiants** : banner from `/credentials/status`: if `missing`, explain in French that EMIT downloads need a
   NASA Earthdata token configured **on the server** (`WEBSIG_EARTHDATA_TOKEN` in `.env`, see `docs/EXPLOITATION.md`),
   that Sentinel-2 works without, and never offer a password field.
5. **Acquisition** : label input prefilled (site id or « zone-AAAAMMJJ »), JobProgress (existing), cancel, on success
   refresh the scene library and toast.
6. **Bibliothèque de scènes** : list from `/scenes` (sensor, kind, date, bands, id), per scene: « Aperçu » toggles a
   raster layer on the map using `/scenes/{id}/tiles` (fit to `/info` bounds), « Supprimer » with in-UI confirm,
   and for a same-day hsi+msi couple « Utiliser pour le recalage » → switches to the Recalage tab with both preselected.
7. Robust: errors shown in French, buttons disabled while running, works at 760 px, no new npm dependency.

## Acceptance
- [ ] `cd frontend; npm run build` and `npx oxlint src` pass; no change outside allowed files.
- [ ] Notes: components created, any contract ambiguity.

## Notes (delegate fills in)

Delegate: Claude sub-agent (in place of Codex B). Not committed.

**Files**
- Created `frontend/src/features/data/`: `DataPanel.tsx` (orchestrates the tab), `ZoneSection.tsx` (1), `SearchForm.tsx` (2),
  `SearchResults.tsx` (3: pair cards + collapsible EMIT / S2 lists + empty states), `CredentialsBanner.tsx` (4),
  `AcquisitionBox.tsx` (5: label, EMIT toggle, `useJob` + `JobProgress` + cancel), `SceneLibrary.tsx` (6),
  `DataLayers.ts` (MapLibre hooks: `useRoiLayer` with rectangle drawing, `useFootprintLayer`, `useScenePreviews`),
  `dataUtils.ts` (formatting fr-FR, bbox size, RGB band choice, French error mapping).
- Deleted `frontend/src/features/data/DataPanelStub.tsx`.
- `frontend/src/api/client.ts`: appended types `Bbox, Site, CredentialsStatus, SearchSensor, SearchRequest, EmitGranule,
  S2Item, ScenePair, SearchResponse, AcquireRequest, AcquireResult, SceneInfo` and `dataApi` (sites, credentials,
  search(body, signal), acquire, scenes, deleteScene, sceneInfo, sceneTileUrl). Nothing above was modified.
- `frontend/src/styles.css`: appended a `data-*` block (+ `.visually-hidden`).
- `frontend/src/App.tsx`: `DataPanel` replaces the stub; `preselect` state + `onUseForCoregistration` → switches to Recalage.
- `frontend/src/features/processing/CoregistrationPanel.tsx`: optional `initialHsi` / `initialMsi` props (initial select
  values + sync effect if they change).

**Map**: layers `data-roi` (line) + `data-roi-fill`, `data-footprints` (line) + `data-footprints-fill` (EMIT orange,
S2 blue, click → `Popup.setText`), `data-preview-<scene_id>` rasters inserted below `aoi-line`. Sources/layers are added
once per map and updated with `setData`, all removed on unmount. Drawing: « Dessiner une emprise » toggles a mode
(aria-pressed) → crosshair, `map.dragPan.disable()` (restored after), press-drag draws, release (also outside the canvas)
finishes, < 6 px drag is ignored, Échap cancels and restores the previous rectangle. No new dependency.

**Commands** (from `frontend/`): `npm run build` → `tsc -p tsconfig.json && vite build` … `✓ built in 1.50s`
(only the pre-existing > 500 kB chunk warning); `npx oxlint src` → no output, exit 0.
Not run: browser/E2E check (no backend for `/api/data/*` at the time of writing).

**Contract ambiguities resolved (please confirm)**
1. `GeoJSON.Polygon` in the ticket → typed as `import("geojson").Polygon` (UMD global not usable in modules).
2. `SceneInfo.descriptions` typed `string[]` as written (the processing `RasterInfo` uses `(string | null)[]`).
3. `score` sorted ascending ("lower is better", as in T-009 `pairs.py`); the UI re-sorts defensively.
4. HSI preview bands: nearest **good** band to 650/550/470 nm; MSI: nearest to 665/560/490 nm (gives `3,2,1` for the
   B02,B03,B04… manifest order). Falls back to `3,2,1` (msi) / `1,1,1` (hsi) if < 3 bands.
5. Default label: the site id when the search bbox is exactly the selected site's bbox, else `zone-AAAAMMJJ` with the
   **EMIT acquisition date of the pair** (today's date carries no information). Validated client-side with
   `^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$` (scene_id charset); the server stays authoritative.
6. Acquisition `bbox` = the bbox of the search that produced the pair (not the zone as edited afterwards).
7. « Inclure le granule EMIT » checkbox (default off when credentials are `missing`) → `emit_id: null` for S2-only.
   With EMIT kept and credentials missing, the 422 `detail` is shown verbatim.
8. « Utiliser pour le recalage »: in the library for **same UTC day** hsi + msi couples (as specified), and also after
   a successful acquisition for the hsi + msi among `job.result.scenes` (pairs may be up to `max_pair_gap_days` apart).
9. `DataPanel` stays mounted while hidden (like `AnnotationPanel`) so a running acquisition survives tab switches;
   when the tab is inactive, drawing is cancelled and all `data-*` layers are hidden (visibility `none`).
10. `App.tsx`: map clicks no longer jump to the Annotation tab **while on the Données tab** (otherwise drawing /
    footprint popups would switch tabs). Other tabs unchanged.
11. Errors: FastAPI 422 validation arrays (no string `detail`) become a French fallback; 502/503/504 →
    « Catalogue distant indisponible : … ». Search can be cancelled (AbortController).

**Open points**: rectangle drawing is mouse-only (no touch gesture); the backend `/api/data/search|acquire|sites|
credentials/status|scenes/{id}/…` routes were not available to test against.

## Review (orchestrator fills in)
- Delegated to a Claude sub-agent (Codex quota exhausted), interrupted by a rate limit and resumed. Build and lint OK.
- Bugs found by the new E2E `data.spec.ts` and fixed by the orchestrator:
  1. Framing requested before MapLibre's `load` event was lost (map null), so the ROI and preview were drawn off-screen. Now queued (`pendingFit`) and applied when the map is ready.
  2. Scene previews took 1.9 s per tile and saturated the API (health check failed). Fixed server-side: a 3-band uint8 preview COG per scene, overviews (≤ 16 bands), a render concurrency cap, and a GDAL cache. Tiles now take 0.07–0.19 s.
  3. nginx kept the old api container IP after a redeploy, giving 502 on every /api call. Fixed with Docker DNS re-resolution (`resolver 127.0.0.11`).
- Header shows both basins. E2E: 5/5.
- Decision: **accepted with fixes**.
