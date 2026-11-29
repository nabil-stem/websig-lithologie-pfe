# T-006 — M4 annotation UI: seeds (click + CSV), segmentation launch, polygons on the map

- **Milestone:** J6 + J8 frontend (see `docs/CONTEXT.md` §8)
- **Assignee:** Codex (delegate) — reviewed by Claude. Backend is built IN PARALLEL by Claude against the
  same contract below: do not touch `backend/`.
- **Status:** in progress

## User (design for them)
An OCP field geologist in Khouribga. Knows the Ouled Abdoun series (phosphate layers, limestone/dolomite,
marls, chert, spoil heaps), receives drill-hole lists in **Lambert Nord Maroc (EPSG:26191)**, thinks in
degrees and hectares, works on a laptop, French UI only. Must never see raw JSON or stack traces.
Workflow: inspect spectra → place seeds per lithology (or import drill holes) → run propagation →
review polygons and areas → export to their GIS (GPKG/SHP) → iterate on parameters.

## Files allowed to change
- `frontend/src/features/annotation/*` (create: `AnnotationPanel.tsx`, `SeedLayer.ts`, `SegmentationLayer.ts`,
  `SeedTable.tsx`, `SeedCsvImport.tsx`, `SegmentationForm.tsx`, `SegmentationResult.tsx`, `useSeeds.ts`, …)
- `frontend/src/api/client.ts` — **append only** the M4 types and calls below (do not change existing ones)
- `frontend/src/App.tsx` — replace the current `AnnotationPanel` with the new one, pass the MapLibre `map`
  instance and the map clicks; keep everything else (HealthBadge, CoregistrationPanel, cube layer, tabs)
- `frontend/src/styles.css` — append only (reuse existing CSS variables / classes: panel, btn, field, kv, …)

## API contract (backend implements exactly this; base path `/api/processing`)

```ts
export interface Seed { lon: number; lat: number; class_name: string; source: "click" | "csv"; id?: string | null }
export interface LithologyPreset { name: string; color: string; hint: string }
export interface SegmentationPresets { lithologies: LithologyPreset[]; csv_crs: Record<string, string> }  // code → label
// GET  /segmentation/presets                       → SegmentationPresets
// POST /seeds/csv  (multipart: file, crs="EPSG:4326", default_class="Phosphate")
//      → { seeds: Seed[]; errors: { line: number; error: string }[]; crs: string; rows_read: number }
export interface SegmentationParams {            // all optional when sending; backend has defaults
  method: "region_growing" | "random_walker";   // default region_growing
  metric: "sam" | "weighted";                   // default sam
  sam_threshold_deg: number;                    // default 5.0  (slider 1–15°)
  weighted_threshold: number;                   // default 0.05
  connectivity: 4 | 8;                          // default 8
  spectral_range: "full" | "swir";              // default full ; swir = 2000–2450 nm
  rw_components: number; rw_beta: number; rw_min_probability: number;
  ndvi_exclusion: boolean; ndvi_max: number;    // default true, 0.30
  absorption_validation: boolean;               // default true
  absorption_keys: ("fe3_900" | "aloh_2205" | "sioh_2250" | "co3_2330" | "cfa_2150")[]; // default aloh,co3,fe3
  absorption_k_mad: number; absorption_mad_floor: number; phosphate_preset: boolean;
  opening_radius_px: number; closing_radius_px: number;
  min_area_ha: number;                          // default 0.5
  simplify_m: number; margin_m: number;         // default 10, 1500
  max_pixels: number;
}
// POST /segmentation  body { cube_job_id: string; seeds: Seed[]; params?: Partial<SegmentationParams> }
//      → 202 JobAccepted (existing type) ; 422 { detail } (e.g. Random Walker with one class)
// progress via existing GET /jobs/{id} + useJob()
export interface SegmentationClassResult {
  name: string; code: number; color: string;
  seeds_given: number; seeds_used: number;
  propagated_px: number; after_absorption_px: number; final_px: number;
  final_area_ha: number; polygons: number; mean_sam_deg: number | null;
}
export interface SegmentationReport {
  job_id: string; cube_job_id: string; generated_at: string;
  method: { method: string; metric: string; threshold_label: string };
  window: { bounds_wgs84: [number, number, number, number]; resolution_m: number; width: number; height: number;
            overview_factor: number; hsi_bands_used: number; spectral_range: string };
  classes: SegmentationClassResult[];
  seeds_rejected: { id?: string | null; class_name: string; lon: number; lat: number; reason: string }[];
  excluded: { ndvi_px: number; nodata_px: number };
  absorption: Record<string, unknown> | null;
  warnings: string[];            // French, show prominently (e.g. "< 5 graines pour Silex")
  limitations: string[];         // French, show in a <details>
  files: { geojson: string; gpkg: string; shp: string; mask: string; seeds: string; report: string }; // file names
}
// GET /segmentation/{job_id}/report  → SegmentationReport
// GET /segmentation/{job_id}/geojson → GeoJSON FeatureCollection (EPSG:4326);
//     feature.properties: { class: string; code: number; color: string; area_ha: number; mean_sam_deg: number|null }
// downloads: existing GET /files/{job_id}/{name}
// spectrum (existing): api.spectrum(cube, lon, lat) ; cube job id = App's cubeJobId
```

## UI requirements
1. **Mode toggle** at the top of the panel: « Inspecter » (map click → existing `SpectralInspector`) vs
   « Placer des graines » (map click → add a seed of the active class). Cursor `crosshair` in seed mode.
2. **Lithology palette** from `/segmentation/presets` (+ « Autre classe… » free text with a generated colour).
   Active class highlighted; each chip shows its seed count; hint as tooltip.
3. **Seeds on the map**: MapLibre GeoJSON source + `circle` layer coloured by class (white stroke), drawn above
   the cube layer and the AOI; popup/tooltip with id/class. Must survive re-renders (add once, then `setData`).
4. **Seed table**: class, id, source, coordinates (5 decimals), delete button; « Tout effacer » with confirm
   inside the UI (no `window.confirm`); export seeds as CSV (client-side Blob). Persist seeds in
   `localStorage` (key `websig.seeds`).
5. **CSV import**: file input + CRS select (from presets; default EPSG:26191 if present, label it « référentiel
   OCP usuel ») + default class → shows `rows_read`, accepted count, per-line errors list; « Ajouter » appends.
   Short help: expected columns (X/Y or lon/lat, sondage/id, faciès/classe).
6. **Parameters form** (in `<details>` « Paramètres avancés » except method + SAM threshold): method radio
   (« Croissance de région » / « Random Walker »), SAM slider in **degrees** with the value shown, spectral
   range, NDVI exclusion toggle + threshold, SWIR validation toggle + feature checkboxes with French labels
   (Fe³⁺ 900 nm, Al-OH 2205 nm, Si-OH 2250 nm, CO₃ 2330 nm, CFA 2150 nm « faible »), k MAD, phosphate preset,
   min area (ha), margin (m). Disable Random Walker radio with an explanation when < 2 classes.
   Inline guidance: « ≥ 5 graines par classe recommandées » with per-class counts in orange when < 5.
7. **Launch** → `JobProgress` (existing) → on success fetch report + geojson:
   - Polygons layer (fill opacity slider default 0.45 + outline) coloured by `properties.color`, above cube,
     below seeds; click popup: classe, surface (ha, 2 decimals), SAM moyen (°). Fit bounds to `window.bounds_wgs84`.
   - Result card: per-class table (graines utilisées/données, px propagés → après SWIR → final, surface ha,
     polygones, SAM moyen °), totals, warnings (orange box), limitations (`<details>`), rejected seeds list,
     downloads (GeoJSON, GeoPackage, Shapefile .zip, masque GeoTIFF, graines, rapport JSON) using
     `/api/processing/files/{id}/{name}`.
   - Wording: « compatible phosphate », never « phosphate détecté ».
8. Handle errors in French (422 detail, network) without crashing; disable launch while running or
   when no cube / no seeds.
9. Accessibility: buttons are `<button>`, inputs labelled, focus-visible kept; works at 760 px width.

## Acceptance criteria
- [ ] `cd frontend; npm run build` passes (tsc strict) and `npx oxlint src` is clean.
- [ ] No change outside the allowed files; existing M3 panel and inspector still work (code paths untouched).
- [ ] Notes list the components created and any contract ambiguity found.

## Notes (delegate fills in)

- Implémentation frontend par Codex, le 2026-11-29. Aucun fichier backend modifié par Codex ; les
  changements backend présents dans l'espace partagé appartiennent au travail parallèle de Claude.
- Fichiers créés dans `frontend/src/features/annotation/` :
  - `AnnotationPanel.tsx` : modes de clic, palette serveur/classes personnalisées, orchestration de la
    propagation, suivi via `useJob`/`JobProgress`, annulation et reprise du suivi/chargement des résultats.
  - `useSeeds.ts` : persistance `websig.seeds`, validation des données relues, ajout/suppression/vidage.
  - `SeedLayer.ts` : source GeoJSON persistante, cercles par classe, infobulle identifiant/classe,
    curseur de placement et mise à jour par `setData`.
  - `SeedTable.tsx` : coordonnées à cinq décimales, suppression, confirmation intégrée du vidage,
    export CSV WGS84 par Blob.
  - `SeedCsvImport.tsx` : validation multipart, référentiels des presets (EPSG:26191 privilégié),
    classe par défaut, bilan et erreurs par ligne, ajout explicite des graines acceptées.
  - `SegmentationForm.tsx` : paramètres, seuil SAM en degrés, filtres NDVI/absorptions, morphologie,
    contrôle des classes pour Random Walker, rappel des seuils à confirmer avec l'encadrant.
  - `SegmentationLayer.ts` : remplissage/contour sous les graines, opacité, popup classe/ha/SAM,
    cadrage sur les limites du rapport.
  - `SegmentationResult.tsx` : bilan par classe et totaux, avertissements, limites, graines rejetées,
    six liens de téléchargement SIG.
  - `annotationUtils.ts` : couleurs déterministes, formatage français et erreurs lisibles.
- Fichiers existants modifiés : `frontend/src/api/client.ts` (ajout en fin de fichier des types et
  appels M4 via le helper `request`, export `annotationApi`), `frontend/src/styles.css` (ajout uniquement,
  réutilisation des variables/classes), `frontend/src/App.tsx` (remplacement du panneau et passage
  carte/clic/cube/activité). Le panneau reste monté entre onglets pour conserver le suivi et les couches ;
  le composant `SpectralInspector` existant est utilisé en mode inspection. Les fichiers M3, inspecteur
  et carte partagée sont inchangés. Seule cette section Notes du ticket a été complétée.
- Vérifications exécutées depuis `frontend/`, sans installation de paquet :
  - `npm run build` : code de sortie **0** (deux exécutions réussies). Dernière sortie : TypeScript
    strict puis Vite 8.4.0, **39 modules transformés**, `built in 1.37s`. Avertissement Vite sur les
    bundles de plus de 500 kB : bundle principal 1 350,79 kB, SpectralChart 4 638,35 kB ; aucun échec.
  - `npx --no-install oxlint src` : code de sortie **0**, aucune sortie.
  - Commande demandée exactement, `npx oxlint src` : code de sortie **0**, aucune sortie.
  - Smoke test Node hors ligne (`node --input-type=module`, script envoyé sur stdin, `fetch` simulé) :
    vérifie routes, champs multipart, corps JSON, liens encodés, détail 422/fallback réseau français,
    couleurs, préservation des préfixes des fichiers à ajout uniquement et absence de diff dans
    `features/processing`/`map`. Dernier résultat : code **0**, `PASS: offline M4 API routes, multipart
    and JSON payloads, French error handling, class colours, append-only files and unchanged
    processing/map sources.` Le premier essai de ce script avait échoué (code **1**) car le pipe
    PowerShell transformait les accents des chaînes attendues en `?` ; utilisation d'échappements
    Unicode dans le script de vérification, puis réussite sans changement du code applicatif.
  - `git diff --check` : code de sortie **0**, aucun problème d'espacement ; avertissements Git de
    normalisation LF/CRLF uniquement. `git diff --check -- frontend/src` : code de sortie **0**,
    aucun problème d'espacement (même avertissement LF/CRLF pour le client API).
- Questions ouvertes / contrat : aucune ambiguïté bloquante trouvée, aucune interface modifiée.
  Les valeurs des paramètres avancés non détaillées dans le ticket suivent le schéma backend existant,
  consulté en lecture seule. Validation visuelle à 760 px et scénario navigateur/API réel non exécutés ;
  les vérifications ci-dessus ne constituent pas un test de segmentation réelle.
- Aucun commit, push ni installation de dépendance.

## Review (orchestrator fills in)
- Diff read: the contract is respected (URLs, multipart `file`/`crs`/`default_class`, report/geojson types). Map layers are added once, then `setData` with cleanup. The panel stays mounted while hidden, so seeds and polygons survive tab switches. Popups use `setText` (no HTML injection from CSV ids).
- Orchestrator changes: default SAM 5° → 3° plus the 2–4° guidance under the slider (ADR-002 real-data calibration).
- Checks: `npm run build` OK, `oxlint` clean. Browser visual check still pending (Chrome extension not connected).
- Decision: **accepted**. Codex, one run, in parallel with the backend.
