# CLAUDE.md — PFE 2 : Recalage géométrique & WebSIG de segmentation lithologique

You are building **PFE 2 (Modules 3 & 4)** of a WebSIG shared with PFE 1, for geologists
working on the Khouribga phosphate basin (Morocco).
**Read `docs/CONTEXT.md` before any non-trivial task** (decisions: `docs/decisions/ADR-*.md`; user guide: `docs/GUIDE_GEOLOGUE.md`) — it holds the spec (verbatim),
the data inventory, the prior-work audit, the gap analysis and the roadmap (J0–J10).
The original spec is `CAHIER DES CHARGES PFEs (1).pdf` in this folder.

---

## 1. Non-negotiable stack (imposed by the cahier des charges)

| Layer | Must use |
|---|---|
| API | **FastAPI** (async), routes under **`/api/processing/...`** (PFE 1 owns `/api/data/...`) |
| Heavy work | **Celery + Redis** — any call > ~1 s (registration, fusion, propagation, export) is a task, never inline in a request |
| Frontend | **React + TypeScript (Vite)**, **MapLibre GL JS**, **Plotly.js** for spectra |
| Science | NumPy, SciPy, Rasterio, GeoPandas, Shapely, pyproj, netCDF4, h5py, scikit-image |
| Deploy | **docker-compose**: `frontend`, `api`, `worker`, `redis` (+ shared `data` volume) |
| Outputs | Fused tensor as **COG**; registration report as **JSON** (RMSE); segmentation as **GeoJSON** |

Do not swap a mandated component for a "simpler" one (no SQLite job queue, no threads
instead of Celery, no Leaflet+Chart.js mix unless the team decides it).

## 2. Target repository layout (monorepo, this folder becomes the repo root)

```
backend/
  app/
    main.py                 FastAPI app, routers, CORS, /api/health
    core/config.py          pydantic-settings (DATA_DIR, REDIS_URL, …) — no hard-coded paths
    api/data/               PFE 1 territory (stubs only on our side)
    api/processing/         PFE 2: coregistration.py, spectrum.py, seeds.py, segmentation.py, jobs.py, files.py
    schemas/                Pydantic models; scene.py = SceneProduct (PFE 1 ↔ PFE 2 contract)
    worker/celery_app.py    Celery app; tasks/ m3_tasks.py, m4_tasks.py
  geocore/                  PURE library, no FastAPI/Celery imports, fully unit-tested
    io/                     read manifests, COG writer, tiles, pixel spectra
    m3_coregistration/      grid.py, synth_bands.py, phase_corr.py, windows.py, model.py, fusion.py, report.py
    m4_segmentation/        seeds.py, similarity.py (SAM, weighted), region_growing.py,
                            random_walker.py, filters.py (NDVI, SWIR band depth), morphology.py, vectorize.py, export.py
  tests/                    unit/ (geocore), api/ (TestClient, Celery eager), fixtures/
  scripts/make_fixtures.py  builds SceneProduct fixtures from the real Khouribga files
frontend/src/
  features/data/            PFE 1 territory
  features/processing/      PFE 2: CoregistrationPanel, RegistrationReport, SpectralInspector,
                            SeedLayer, SeedCsvUpload, SegmentationPanel, VectorLayer, ExportMenu
  map/                      shared MapLibre canvas, layer registry
  api/                      typed client generated/kept in sync with OpenAPI
docker-compose.yml  .env.example  docs/  data/ (git-ignored: raw/ interim/ processed/ jobs/)
```

Principle: **`geocore` holds all science and is testable alone; API and tasks are thin
façades.** A Celery task = load inputs → call `geocore` with a progress callback → write
outputs to `data/jobs/<job_id>/` → return a small JSON summary.

## 3. API contract for PFE 2 (keep OpenAPI accurate)

| Method | Route | Behaviour |
|---|---|---|
| POST | `/api/processing/coregistration` | body: `hsi_scene_id`, `msi_scene_id`, params (fc, window, stride, model) → `202 {job_id}` |
| GET | `/api/processing/jobs/{job_id}` | `{state, progress 0–1, step, message, result?, error?}` ; `GET …/events` SSE optional |
| DELETE | `/api/processing/jobs/{job_id}` | revoke/cancel |
| GET | `/api/processing/coregistration/{job_id}/report` | the RMSE JSON report |
| GET | `/api/processing/files/{job_id}/{name}` | download COG/exports, supports HTTP Range |
| GET | `/api/processing/tiles/{job_id}/{name}/{z}/{x}/{y}.png?bands=3,2,1` | XYZ PNG tiles (EPSG:3857) from a job raster, 2–98 % stretch |
| GET | `/api/processing/rasters/{job_id}/{name}` | WGS84 bounds + band list of a job raster (map framing) |
| GET | `/api/processing/spectrum?cube=<job_id>&lon=&lat=` | pixel profile from the fused COG: `sentinel2[]`, `hsi[]` (`wavelength_nm`, `reflectance`) |
| GET | `/api/processing/segmentation/presets` | Ouled Abdoun lithologies (name, colour, hint) + accepted CSV CRS |
| POST | `/api/processing/seeds/csv` | multipart `file`, `crs` (EPSG:4326/26191/26192/32629), `default_class` → seeds + per-line errors |
| POST | `/api/processing/segmentation` | `{cube_job_id, seeds[], params}` → `202 {job_id}`; seeds live client-side (localStorage) and are saved in `job.json` |
| GET | `/api/processing/segmentation/{job_id}/report` · `/geojson` | per-class stage counts, warnings, limitations · EPSG:4326 polygons (`class, code, color, area_ha, mean_sam_deg`) |
| GET | `/api/processing/segmentation/{job_id}/export?format=geojson\|gpkg\|shp\|tif\|seeds` | 307 to the file |
| POST | `/api/processing/segmentation/{job_id}/rapport` | `{title, author, organisation, notes}` → `202 {job_id}` (kind `report`): HTML report + `rapport_lithologique.zip` (PNG 300 dpi/SVG figures, CSV, GIS layers) |
| GET | `/api/processing/rapports/{job_id}` | the self-contained HTML report, inline, strict CSP (no scripts) |
| GET | `/api/processing/segmentation/{job_id}/validation-plan?per_class=&min_distance_m=&boundary_buffer_m=&include_unclassified=&seed=&format=geojson\|csv\|gpx` | stratified random field-check plan (Olofsson 2014): strata = map classes + « Non classé », nodata excluded via `segmentation_valid.tif`; CSV = field form (`;`, decimal comma, Lambert 26191) |
| POST · GET | `/api/processing/segmentation/{job_id}/validation` | multipart filled form (`classe_observee`) → error matrix, OA/UA/PA, area-weighted estimates + 95 % CI, saved as `validation_terrain.json` (report § 7) |

Errors: `4xx` with `{detail}` in French for user-facing messages. Units always explicit in field names (`_px`, `_m`, `_nm`, `_rad`).

## 4. Scientific rules (these are graded — get them right)

- **Reuse the validated M3 method** from `../Phosphate_Detection_/src/recalage.py` (details in CONTEXT §4.1): 60 m snapped common grid, FWHM-averaged synthetic S2 bands from HSI, Hann + Gaussian low-pass weighted phase correlation (fc 0.15, upsample 100), 128/64 sliding windows, r ≥ 0.5 & 3-MAD filter, translation-vs-affine parsimony (≥ 20 % gain), **one single interpolation** for shift+reprojection+upsampling, 258-band int16 COG (scale 1e4, nodata −9999, 512 tiles, DEFLATE pred 2, PIXEL interleave, overviews).
- **Affine tuples** passed between geocore functions use **rasterio `Affine` order**
  `(a, b, c, d, e, f)` with `x = a·col + b·row + c`, `y = d·col + e·row + f` (NOT GDAL's
  `to_gdal()` order). `CommonGrid.transform`, `RasterStack.transform`, `fuse_to_cog` all follow it.
- **Transform convention:** always moving(HSI) → reference(S2 grid). Document the sign of `dx, dy` in every report; test direction with a known synthetic shift.
- **Report honesty:** the RMSE is the residual dispersion of window shifts, not ground-truth accuracy. Report before/after, n windows kept/rejected, model chosen and why, and a **hold-out** RMSE. Never claim accuracy we did not measure. Upsampling HSI to 10 m does **not** create 10 m detail — say so in the UI.
- Never mutate raw reflectance; never overwrite inputs; every job writes to its own folder with its parameters saved.
- Bad bands (EMIT `good_wavelengths == 0`, water-vapour windows) are nodata, plotted as gaps, excluded from SAM.
- M4 SWIR absorption windows and the NDVI threshold are **configurable parameters with cited defaults**, flagged "to confirm with supervisor" (CONTEXT §7 Q1–2). Do not hard-code mineralogy claims.
- Vector outputs are EPSG:4326 for the map; keep the projected CRS (EPSG:32629) for area computations.

## 5. Engineering rules

- Python 3.12, type hints, `ruff` (line 100), `pytest`. TS strict, `oxlint`/`eslint`, Playwright for E2E.
- Memory: never load a full-AOI cube in RAM in a request; read windows/blocks (`rasterio.windows`), stream exports.
- Tests run **offline** with small synthetic arrays or tiny fixtures (< 5 MB); real-data tests are marked `@pytest.mark.realdata` and skipped when files are absent. Celery tests use `task_always_eager`.
- Config only via env / `core/config.py`. No absolute Windows paths in code (`C:\S2` goes in `.env`).
- **Secrets:** never read, print, copy or commit `copernicus.txt`, `.netrc`, `.env`, tokens. PFE 2 needs no provider credentials.
- Never commit rasters/NetCDF/`data/` contents; `.gitignore` them.
- Code identifiers in English; UI strings and user docs in French.
- Do not modify sibling folders (`../Phosphate_*`, `../version 0`, `../getting sentinel 2 data`) and do not commit in the parent repo (`..`, branch `master`). Copy/port code into this repo instead, citing the origin in the commit message.

## 6. Commands (keep this section true)

```powershell
# backend — uv venv at backend/.venv (Python 3.12; rasterio/GDAL come as wheels)
cd backend
uv venv --python 3.12 .venv ; uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\python.exe -m pytest -q          # offline tests (eager Celery, temp data dir)
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\uvicorn.exe app.main:app --reload                       # http://127.0.0.1:8000/docs
.venv\Scripts\celery.exe -A app.worker.celery_app worker --pool=solo -l info   # Windows: --pool=solo
# Redis for dev: docker run -p 6379:6379 redis:7-alpine   (needs Docker Desktop)
# No Redis: WEBSIG_CELERY_BROKER_URL=memory://  WEBSIG_CELERY_RESULT_BACKEND=cache+memory://
#           WEBSIG_CELERY_ALWAYS_EAGER=true   (tasks then run inside the API process)

# frontend
cd frontend ; npm ci ; npm run dev       # http://localhost:5173, proxies /api to :8000
npm run build ; npx oxlint src

# full stack
docker compose up --build                # UI http://localhost:8080, API :8000
```

Production: `backend/requirements.lock` (regenerate with `uv pip compile pyproject.toml --python-version 3.12
--python-platform x86_64-manylinux_2_28 -o requirements.lock`) is what the image installs. Compose services:
frontend, api (2 uvicorn workers), worker, beat (cleanup every 6 h), redis — all with healthchecks/restart.
Ops guide (FR): `docs/EXPLOITATION.md`. Sites catalogue: `backend/app/resources/sites.json`.

Other tools (from `backend/`, venv python):
- `scripts/make_fixtures.py --site khouribga-center|khouribga --emit <.nc> --s2-safe-dir C:/S2 --data-dir <dir>`
  builds prepared scenes (reference implementation of the PFE 1 contract).
- `scripts/export_contracts.py` regenerates `docs/contracts/` (CI test fails if stale).
- `scripts/calibrate_m4.py --cube-dir <job dir> --truth <csv> --crs EPSG:26191` runs the M4 threshold sweep
  against ground truth (spatial block split; see `docs/QUESTIONS_ENCADRANT.md`).
- Heavy data lives OUTSIDE OneDrive: `C:\websig-data` (set `WEBSIG_HOST_DATA=C:/websig-data` for compose).
- E2E: stack up, then `cd frontend; npx playwright test` (specs in `frontend/tests/e2e`).

Settings: `backend/app/core/config.py`, env prefix `WEBSIG_`, template `.env.example`.
Jobs: `app/services/jobs.py` writes `data/jobs/<id>/job.json`, then submits the Celery task
with `task_id=<id>`. New task = function in `app/worker/tasks/`, add its module to `include`
in `celery_app.py`, report progress via `celery_progress(self)`.

Environment facts (2026-11-29): Windows 11, system Python is 3.14 (**don't use it — use
`backend/.venv`**), Node 22+, `uv` available. Docker Desktop 29.9 + Compose v5.7 are installed
(WSL2). In Git Bash, prefix `export PATH="/c/Program Files/Docker/Docker/resources/bin:$PATH"`.
If Docker Desktop is not running: `Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"`.
`docker compose up -d --build` was verified on 2026-11-29: a demo job ran queued → progress →
succeeded through nginx → api → redis → worker. Sentinel-2 SAFE tiles live in `C:\S2\` (nested
`<NAME>.SAFE\<NAME>.SAFE\GRANULE\...`). Vite dev binds `localhost` (IPv6), so use
`http://localhost:5173`, not 127.0.0.1.

## 7. Orchestration — Claude is the orchestrator

Claude Code plans, owns architecture and contracts, splits work into tickets, delegates,
**reviews every diff**, runs the tests, integrates and commits. Delegates never decide
architecture or touch files outside their ticket.

**Tickets** live in `docs/tickets/T-<nnn>-<slug>.md` (template: `docs/tickets/_TEMPLATE.md`):
goal, context links, files allowed to change, interface to respect, acceptance criteria,
exact test command. One ticket ⇒ one branch (`t<nnn>-slug`) or worktree. Two agents never
edit the same file at the same time.

| Agent | Use it for | How |
|---|---|---|
| **Claude subagents** (Explore / Plan / general-purpose, `isolation: worktree`) | Codebase search, design alternatives, parallel independent tickets | Agent tool |
| **OpenAI Codex CLI** | Self-contained implementation tickets with clear tests (e.g. `geocore` algorithms, exporters, test suites); second-opinion code review | ⚠️ `codex` on PATH (0.136) is too old for the account's models and `codex update` fails. Use the CLI bundled with the desktop app (0.171): `CODEX="/c/Program Files/WindowsApps/OpenAI.Codex_26.1120.6357.0_x64__2p2nqsd0c76g0/app/resources/codex.exe"` (the folder changes when the app updates: `find "/c/Program Files/WindowsApps" -maxdepth 4 -name codex.exe`). Run in background: `"$CODEX" exec -C "$(pwd -W)" -s workspace-write --skip-git-repo-check -o docs/tickets/T-nnn.codex-last-message.md "Read AGENTS.md and CLAUDE.md, then implement docs/tickets/T-nnn-*.md …" </dev/null` · review: `"$CODEX" exec review` |
| **Google Antigravity** (GUI IDE, `~/AppData/Local/Programs/Antigravity`, no CLI) | Frontend UI iteration and browser-based visual checks, run **by the user** | Claude writes the ticket; the user opens the repo in Antigravity and points its agent at `AGENTS.md` + the ticket; Claude reviews the resulting diff |
| **Claude in Chrome** | Visual verification of the running WebSIG, GIFs for the report | browser tools, after `npm run dev` |

Codex quota: the ChatGPT plan has a usage limit ("You've hit your usage limit … try again at HH:MM").
When it hits, do not wait: hand the same ticket to a Claude sub-agent (Agent tool, general-purpose,
background) with the same file-scope rules, then review identically.

Rules for delegation:
1. Delegate only after the interface (function signatures / Pydantic schemas / route) is written down in the ticket.
2. After a delegate finishes: read the full diff, run `pytest`/`ruff`/`npm run build`, check scientific rules §4. Reject or fix before merge.
3. Never pass secrets, credentials or personal data to any delegate prompt.
4. Record in the ticket what was delegated, to whom, and the verification result.

## 8. Definition of done (per ticket / milestone)

- Tests added and passing offline; lint clean; OpenAPI and `frontend/src/api` in sync.
- Long work runs in Celery with visible progress and a cancel path; the UI never freezes.
- Outputs land in `data/jobs/<id>/` with `params.json`; COGs pass `rio cogeo validate`.
- French user-facing text; numbers carry units; limitations stated where they apply.
- `docs/CONTEXT.md` roadmap/decision tables and §6 commands above updated if they changed.
