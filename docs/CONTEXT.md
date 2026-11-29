# PFE 2 — Project Context

> Source of truth for *what* we build and *why*. `CLAUDE.md` says *how* to work.
> Built on 2026-11-29 from `CAHIER DES CHARGES PFEs (1).pdf` and an audit of the
> prior prototypes in the parent folder.

---

## 1. The assignment in one paragraph

Build, inside a **single WebSIG web application shared with PFE 1**, the
algorithmic engine and UI for **Modules 3 & 4**:
**(M3)** sub-pixel co-registration of a hyperspectral cube (EMIT / PRISMA / EnMAP)
onto the Sentinel-2 10 m grid by frequency-domain phase correlation, fusion into one
stacked tensor, export as **Cloud-Optimized GeoTIFF** + a **JSON RMSE report**; and
**(M4)** a semi-automatic **weak-supervision annotation tool**: seeds (CSV of drill
holes or map clicks) → spectral inspector → seeded propagation (Random Walker or
constrained region growing, SAM / weighted distance) → geological filters (NDVI
exclusion, SWIR absorption check) → morphological smoothing → **GeoJSON polygons**
overlaid on the map and exportable. Users are geologists who must never write code.

Study area: **Ouled Abdoun phosphate basin, Khouribga, Morocco**.

---

## 2. Cahier des charges — verbatim (French), parts that bind PFE 2

### Socle imposé aux deux PFE
- Application Web intégrée (WebSIG) accessible via navigateur, pour géologues, **sans écrire de code**, sur des données lourdes.
- **Backend** : API REST asynchrone **FastAPI** ; traitements lourds orchestrés par **Celery + Redis** (« indispensable pour ne pas bloquer l'interface web »).
- **Frontend** : **React.js ou Vue.js** ; carte **Leaflet ou MapLibre GL JS** (dessiner polygones, afficher rasters, superposer masques) ; dataviz **Plotly.js ou Chart.js** (courbes spectrales).
- **Traitement** : NumPy, Rasterio, GeoPandas, h5py (HDF5), netCDF4.
- **Déploiement** : **Docker-compose** réunissant Frontend, Backend, Redis et workers Celery.

### Module 3 — Microservice de recalage géométrique (Co-Registration) et assemblage
- *Traitement Backend* : exécution, **via une tâche de fond**, d'un algorithme de **corrélation de phase dans le domaine fréquentiel** pour estimer les **décalages sub-pixels** entre l'image hyperspectrale et la **grille Sentinel-2 (10 m)**.
- *Rééchantillonnage et Fusion* : création du **tenseur unifié par empilement matriciel**.
- *Mise à disposition Web* : export en **Cloud-Optimized GeoTIFF (COG)**. L'application **notifie l'utilisateur de la fin du traitement**, propose un **lien de téléchargement direct** et **affiche le rapport de calage (RMSE)** généré **au format JSON**.

### Module 4 — WebSIG d'annotation semi-automatique (Weak Supervision)
- *Saisie des graines (Frontend)* : **upload d'un CSV** de coordonnées de forages géolocalisés **ou clic sur la carte** pour placer des points d'ancrage (seeds).
- *Inspecteur spectral Web* : au clic, le backend extrait le **profil spectral du pixel** et le renvoie pour un **graphique interactif (réflectance VNIR/SWIR)**.
- *Moteur de propagation (Backend)* : segmentation guidée (**Random Walks ou croissance de région contrainte**) **en tâche de fond**, annexant les pixels de forte similarité spectrale (**SAM ou distance pondérée**).
- *Contraintes physiques et rendu* : filtres géologiques (**exclusion NDVI**, **validation des creux d'absorption SWIR**) ; **lissage morphologique** ; **vectorisation** ; renvoi d'un **GeoJSON** superposé dynamiquement sur la carte ; **export des masques**.

### Synergie (contract with PFE 1)
1. **Monorepo Git unique.** PFE 1 owns `/api/data/...` (ingestion). **PFE 2 owns `/api/processing/...`** (processing).
2. **One SPA dashboard.** PFE 1 builds search/import components; **PFE 2 builds spectral-analysis and vector-visualisation components.**

### PFE 1 (not ours, but we depend on it)
- M1: draw ROI, date range, cloud slider; query Copernicus / NASA Earthdata / ASI PRISMA; Celery download with progress bar, resume, integrity check.
- M2: low-level HDF5/NetCDF decoding, isolate reflectance tensors + metadata (wavelengths, coefficients); strict clipping to the ROI; filter bad bands; PNG/tile preview.
- **Consequence:** PFE 2's input is PFE 1's output. We must define that hand-off (see §6) and not wait for it — build against fixtures from real Khouribga data.

---

## 3. Data already on disk (real, verified)

| Asset | Location | Facts |
|---|---|---|
| EMIT L3 RFL V002 granule `EMIT_L3_RFL_002_20220819T140214.nc` | `../Phosphate_Coregistration/data/raw/emit/…/` and `../Phosphate_Detection_/data/raw/emit/` | 985 MB, 285 bands 381–2493 nm (~7.4 nm), **248 good bands** (water-vapour gaps ~1327–1450 and ~1800–1960 nm), FLOAT32 `(bands, lat, lon)`, EPSG:4326 ~60 m, acquired 2022-08-19 14:02 UTC |
| Sentinel-2B L2A tiles T29SPS + T29SQS (full SAFE) | `C:\S2\` (outside repo to dodge Windows 260-char path limit) | Same day, 11:06 UTC (~2.7 h before EMIT). EPSG:32629. DN→ρ: `(DN − 1000) / 10000`, DN 0 = nodata (baseline ≥ N0400) |
| S2 AOI crop (12 bands, FLOAT32) + SCL quality raster | `../Phosphate_Coregistration/data/raw/sentinel2/khouribga-demo/2022-08-19/` | 481 × 565 px @10 m, small demo ROI |
| AOI | `../Phosphate_Detection_/data/aoi/khouribga.geojson` | lon −7.00…−6.50, lat 32.60…32.95. EMIT covers ~84–87 % of it |
| Demo ROI | `../Phosphate_Coregistration/data/aoi/sites.json` → `khouribga-demo` | bbox −6.85, 32.75, −6.80, 32.80; fully inside both footprints, 99.6 % clear |
| Test fused cube (13 EMIT bands) | `../Phosphate_Detection_/data/processed/cube_khouribga_20220819_TEST.tif` + `_bandes.json` | 10 m, int16 ×1e4, nodata −9999 |
| Aligned 285-band AOI COG | `../Phosphate_Coregistration/data/processed/khouribga-demo/pair/hsi_cube_aligned.tif` | 6.7 MB, demo ROI |
| Indian Pines benchmark | `../Phosphate_Coregistration/data/raw/benchmarks/indian_pines/` | 145×145×200, for algorithm tests |

Credentials: Copernicus OAuth in `../getting sentinel 2 data/copernicus.txt`; NASA
Earthdata via interactive login / netrc. **Never copy, print or commit them.**
Acquisition is PFE 1's job; PFE 2 should not need them.

---

## 4. Prior work — what to reuse (do not rewrite what is proven)

Four prototypes exist in the parent folder. They are **references, not the product**.

### 4.1 `../Phosphate_Detection_/` — the scientific baseline for M3 (best algorithm)
`src/recalage.py` (572 lines, French), notebooks 00–05, `docs/guide_technique_et_bilan.md`.
GitHub remote: `BILALships/Phosphate_Detection_`.

M3 method, validated on real data:
1. **Common 60 m grid** in EPSG:32629, AOI bounds snapped outward to multiples of 60 m → each 60 m cell = exactly 6×6 S2 pixels.
2. **Synthetic S2 bands from EMIT**: average EMIT bands inside each S2 band's FWHM (B04: 4 bands 656–678 nm; B08: 14 bands 783–880 nm).
3. Resampling: S2 10→60 m `Resampling.average`; EMIT 4326→32629 `Resampling.bilinear`.
4. **Weighted phase correlation**: Hann apodisation + Gaussian low-pass whitening `W(f)=exp(-(fx²+fy²)/(2fc²))`, **fc = 0.15 cyc/px**, upsample 100 (`skimage.registration.phase_cross_correlation`).
5. **Sliding windows** 128×128 px, stride 64 → 99 windows, 70 with ≥95 % valid; filter **r ≥ 0.5 and |shift − median| ≤ 3 MAD**.
6. **Model selection**: translation vs affine; affine kept only if residual improves ≥ 20 % (here 3.6 % → translation).
7. **Single interpolation fusion** to the 10 m grid: per 128-row block, UTM coords → apply (dx,dy) → reproject to lon/lat → `scipy.ndimage.map_coordinates` in the native EMIT cube (one bilinear pass combines shift + CRS change + upsampling).
8. **COG**: 10 S2 bands (B02,B03,B04,B08 native; B05,B06,B07,B8A,B11,B12 20→10 m) + 248 EMIT bands = **258 bands**, int16 scale 10000, nodata −9999, 512 tiles, DEFLATE predictor 2, **PIXEL interleave** (one read = full spectrum), overviews 2/4/8/16. Full AOI ≈ 4–5 GB, 10–15 min.

Measured results (Khouribga, `data/processed/rapport_recalage.json`):

| Metric | Value |
|---|---|
| Synthetic test, weighted (fc 0.15, 256 px, σ 0.01) | median **0.010 px** (0.62 m), max 0.022 px |
| Synthetic test, unweighted | median 0.086 px — weighting is 8× better |
| Real shift at centre | dy +0.117 px, dx +0.009 px → **≈ 7.0 m ± 2.6 m** (EMIT L3 already well georeferenced) |
| RMSE (window shifts) before → after | 0.373 px (22.4 m) → 0.355 px (21.3 m), 69 windows |
| Mean correlation r | 0.9233 → 0.9247 |

⚠️ **Honesty caveat to carry into the UI and the report:** this RMSE is the dispersion
of per-window phase-correlation shifts, not an independent check-point accuracy.
The correction is small because the inputs were already close. Present it as
"residual dispersion", and add a **hold-out window** validation (fit on half the
windows, score on the other half) to make it defensible.

`src/segmentation.py`: pixel spectrum extraction from the COG (1×1 window read), SAM,
and a naive SAM nearest-seed classifier on a local window (**no connectivity, no
filters, no vectorisation, synchronous**) — a start, not M4.

`src/api.py`: FastAPI with `/api/processing/{status,report,coregistration,spectrum,segment}` — **synchronous, no Celery**, hard-coded paths (`C:\S2`). Reuse route names/schemas, not the plumbing.

### 4.2 `../Phosphate_Coregistration/` — best engineering (GeoPhos app)
English package `phosphate_coreg`, FastAPI + React 19 + MapLibre 6 + Vite + Playwright,
77 tests, ruff clean, real end-to-end run on the demo ROI.
Reuse ideas/code for: **XYZ PNG tile server from COG** (`webapp/rasters.py`: `tile`,
`stretch`, `spectrum_at`), COG writer (`preparation.write_cog`), EMIT L3 loader
with cloud mask (`load_emit_l3`), job store/worker isolation, secret handling,
SpectralChart and MapCanvas React components, Playwright E2E setup.
Its registration is a bounded **translation via phase-corr init + NCC refinement** —
less faithful to the spec than 4.1. Uses SQLite + subprocess workers, **not Celery/Redis** → must be replaced.

### 4.3 `../` (git HEAD, files currently deleted from the working tree) and `../version 0/` — "PRJ-16"
Generic M1–M4 library with 88 tests: feature-based (ORB/RANSAC), ECC, phase correlation,
validation campaigns, K-means/SLIC segmentation, `labels_to_geojson`, `mask_to_polygons`.
Synthetic data only. Useful for: **vectorisation helpers**, transform conventions,
validation-campaign pattern, the swipe/curtain comparator UI.
Recover any file with `git -C .. show HEAD:<path>`. Do **not** restore or commit in the parent repo.

### 4.4 `../getting sentinel 2 data/` — PFE 1-side Sentinel-2 downloader (CDSE OAuth). Reference only.

---

## 5. Gap analysis — spec vs. what exists

| Requirement | Status | Work left |
|---|---|---|
| Celery + Redis background tasks | ❌ none of the prototypes | Build worker, task progress meta, cancel, result backend |
| Docker-compose (frontend, api, worker, redis) | ❌ Docker Desktop **not installed** on this PC | Install Docker Desktop (WSL2); write compose + Dockerfiles |
| Phase correlation sub-pixel, background | 🟢 algorithm (4.1) | Port to package, make it a Celery task with progress |
| Fusion tensor + COG | 🟢 (4.1, test mode) | Port, stream by blocks, validate with `rio cogeo validate` |
| Notify end + download link + RMSE JSON in UI | 🟡 JSON exists | Notification (SSE or polling), download endpoint w/ Range, report panel |
| Seeds via CSV upload | ❌ | CSV schema + validation + map display |
| Seeds via map click | 🟡 (GeoPhos map) | Seed layer, class picker, edit/delete |
| Spectral inspector (VNIR/SWIR plot) | 🟢 backend; 🟡 chart | Plotly chart with S2 vs HSI, gap bands, compare seeds |
| Random Walker / constrained region growing | ❌ (only naive SAM) | Implement both; SAM + weighted distance |
| NDVI exclusion | ❌ | From fused S2 B08/B04 |
| SWIR absorption-dip validation | ❌ | Continuum removal + band depth at configurable windows |
| Morphological smoothing | ❌ | open/close, remove small objects, fill holes |
| Vectorise → GeoJSON overlay | 🟡 helpers (4.3) | `rasterio.features.shapes` → GeoPandas → EPSG:4326 |
| Export masks | ❌ | GeoJSON, GeoPackage, GeoTIFF mask, zipped Shapefile |
| Monorepo shared with PFE 1, `/api/processing/*` | 🟡 naming only | Create repo, contract, CI |

---

## 6. Hand-off contract with PFE 1 (to agree with the PFE 1 student)

PFE 2 consumes **prepared scenes**. Proposed manifest written by PFE 1 next to each product
(`data/interim/<scene_id>/manifest.json`), validated by a shared Pydantic model
`backend/app/schemas/scene.py::SceneProduct`:

```json
{
  "scene_id": "emit_20220819T140214_khouribga",
  "sensor": "EMIT | PRISMA | ENMAP | SENTINEL2",
  "kind": "hsi | msi",
  "acquired_at": "2022-08-19T14:02:14Z",
  "roi_geojson": { "type": "Polygon", "coordinates": [] },
  "crs": "EPSG:4326",
  "raster_path": "data/interim/<scene_id>/reflectance.tif | .nc",
  "reflectance_scale": 1.0,
  "nodata": -9999,
  "bands": [ { "index": 1, "name": "b001", "wavelength_nm": 381.0, "fwhm_nm": 8.5, "good": true } ],
  "quality_mask_path": "optional: cloud / SCL mask",
  "checksum_sha256": "…"
}
```

Until PFE 1 ships, a **fixture builder** (`backend/scripts/make_fixtures.py`) creates these
manifests from the files in §3 (demo ROI first, full AOI later). The frontend gets a scene
picker fed by `GET /api/data/scenes` (PFE 1) — stub it in PFE 2's dev mode.

---

## 7. Decisions taken by default (open to change)

| Topic | Default | Why |
|---|---|---|
| Frontend | **React 19 + TypeScript + Vite** | Both prototypes use it; reusable components |
| Map | **MapLibre GL JS** | Raster tiles + GeoJSON + draw; already proven in GeoPhos |
| Charts | **Plotly.js** (`react-plotly.js` or plotly.js-dist-min) | Spec option; zoom/hover on 258-band spectra |
| Raster tiles to the map | Backend XYZ PNG tiles from COG (rio-tiler or GeoPhos `rasters.tile`) | Never ship the cube to the browser |
| Job notification | Polling `GET /api/processing/jobs/{id}` every 1–2 s, upgrade to **SSE** | Simple, proxy-friendly |
| Celery on Windows dev | `--pool=solo`; production in Docker (Linux) | Celery prefork unsupported on Windows |
| Python | 3.12, conda-forge env (GDAL wheels painful on Windows) | Miniforge already installed |
| Default HSI | EMIT L3 (PRISMA/EnMAP via the same manifest later) | Only real data we have |
| Python naming | English identifiers, French UI text and docs | Team-readable code, French-speaking jury/users |
| M4 default algorithm | Constrained region growing (SAM ≤ θ, 8-connectivity from seeds, NDVI/SWIR gates); Random Walker as second method on PCA-reduced bands | Region growing is explainable to geologists; RW needs ≥2 classes |

### Questions to settle with the supervisor (track answers here)
1. ~~Which SWIR absorption windows define "phosphate-compatible"?~~ **Proposed in [ADR-001](decisions/ADR-001-swir-absorption-features.md):** francolite has no strong VNIR-SWIR feature, so pixels are validated against the seeds' band depths at Fe³⁺ 900, Al-OH 2205, Si-OH 2250 and CO₃ 2330 nm, plus the weak CFA 2150 nm indicator. The supervisor must confirm the thresholds.
2. NDVI exclusion threshold (default 0.30?).
3. Drill-hole CSV format: columns, CRS (WGS84 vs Merchich / Lambert Nord Maroc EPSG:26191), lithology vocabulary.
4. Is PRISMA/EnMAP data expected for the defense, or is EMIT enough?
5. Single-user local deployment or multi-user server (auth needed?).
6. Repo hosting: create new monorepo or reuse `BILALships/Phosphate_Detection_`?

---

## 8. Roadmap (milestones, each demo-able)

| # | Milestone | Done when |
|---|---|---|
| **J0** ✅ 2026-11-29 — compose verified (nginx→api→redis→worker) | Monorepo skeleton | `backend/` FastAPI + Celery + Redis, `frontend/` React+MapLibre, compose up green, `/api/health`, CI lint+tests |
| **J1** ✅ T-002 — real `khouribga-center` scenes in `data/interim/` | Fixtures + scene contract | `SceneProduct` model, fixture builder on demo ROI, `GET /api/data/scenes` stub |
| **J2** ✅ T-001 + T-003 — reproduces the Khouribga report exactly | M3 engine as library | Ported weighted phase correlation + windows + filter + model selection; synthetic tests ≤ 0.05 px median; real demo-ROI run reproduces §4.1 order of magnitude |
| **J3** ✅ real run 81 s: affine (hold-out 12.9 m vs translation 17.5 m), RMSE 24.8→16.2 m, 258-band COG 1.16 GB | M3 as service | `POST /api/processing/coregistration` → Celery job with progress; COG validated; `report.json` with hold-out RMSE; download w/ Range |
| **J4** ✅ form, progress, notification, report, downloads, RGB preview COG (tiles 0.1–0.4 s), before/after comparator (T-007) | M3 UI | Launch form, progress bar, end-of-job toast, RMSE report panel, before/after swipe, COG layer on map, download button |
| **J5** ✅ inspector (3-pixel compare, gaps, absorption markers); browser visual check pending | Spectral inspector | Click → `GET /api/processing/spectrum` → Plotly VNIR/SWIR chart, S2 vs HSI, bad-band gaps, pin & compare |
| **J6** ✅ click + CSV seeds (WGS 84 / **Lambert Nord Maroc EPSG:26191**), table, localStorage | Seeds | Map-click seeds w/ class, CSV upload w/ validation report, seed table, persistence per project |
| **J7** ✅ T-005 + Celery task: region growing / Random Walker, real run 13 s on 289k px × 248 bands | Propagation engine | Region growing + Random Walker, SAM/weighted distance, Celery job, tests on synthetic + Indian Pines |
| **J8** ✅ NDVI, SWIR validation (ADR-001), morphology, GeoJSON overlay, GPKG/SHP/GeoTIFF exports (ADR-002) | Geological filters + vector output | NDVI mask, SWIR band-depth gate, morphology, vectorise, GeoJSON overlay w/ per-class style, exports (GeoJSON/GPKG/TIFF/SHP zip) |
| **J9** ✅ PFE 1 M1–M2 built (T-009/T-010): EMIT (CMR, token-auth resumable download) + Sentinel-2 (STAC windowed COG reads), recommended pairs, acquisition jobs, scene library; **Benguerir (Gantour) added** | Integration with PFE 1 | Real `/api/data/*` scenes flow into M3 → M4 end-to-end in compose |
| **J10** 🟡 production hardening (lock, healthchecks, beat cleanup, nginx), Playwright 5/5, perf ×3–25; **Benguerir complete end-to-end** (EMIT downloaded and verified, registration 82 s, segmentation 17 s; `docs/RESULTATS_SITES.md`); blocked only on OCP ground truth (calibration). **Geologist's report** (T-011): printable HTML + ZIP of 7 figures (workflow diagram, registration vectors, map, surfaces, spectra + continuum removal, band depths, NDVI), CSV and GIS layers, ≈ 10 s. **Field validation**: stratified random plan (GeoJSON/CSV/GPX, buffers from boundaries, seeds and other points) → filled form → error matrix with Olofsson 2014 area-weighted OA/UA/PA and 95 % CI, report § 7; valid-data mask so nodata is never sampled as « Non classé ». **Polygon ROI**: drawn vertex by vertex in the Données tab (closes on first vertex / double-click / Entrée, self-intersection refused client- and server-side), search on its bounding box, acquisition sends `roi` → strict clip, pixels outside → nodata (E2E `roi.spec.ts`, catalogues mocked) | Hardening + defense | Full-AOI run, perf (tiles < 300 ms), E2E Playwright, user guide FR, report figures, demo script |
