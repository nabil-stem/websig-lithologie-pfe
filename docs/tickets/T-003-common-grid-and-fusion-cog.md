# T-003 — M3: common 60 m grid from real rasters + single-interpolation fusion → 10 m COG

- **Milestone:** J2 (see `docs/CONTEXT.md` §4.1 points 1–3, 7–8)
- **Assignee:** Codex B (delegate) — reviewed by Claude
- **Status:** in progress — runs IN PARALLEL with T-002 (other agent) and T-004 (Claude): touch only your files

## Goal
Two pure functions in `geocore.m3_coregistration` that turn a multispectral stack (Sentinel-2, metric CRS,
10 m) and a hyperspectral cube (EMIT, native EPSG:4326 grid) into (1) the co-gridded 60 m reference/moving
bands that `register_grids` (T-001, done) consumes, and (2) after registration, the **fused tensor** on the
Sentinel-2 10 m grid written as a **Cloud-Optimized GeoTIFF**, streamed by blocks, with ONE bilinear
interpolation of the HSI combining shift + reprojection + upsampling.

## Context (read-only references)
- Port from `../Phosphate_Detection_/src/recalage.py`: `construire_grille_commune` (lines 120–208) and
  `exporter_cube_cog` (line 413 → end). Do NOT edit that folder.
- Existing engine (do not modify): `backend/geocore/m3_coregistration/{grid,model,synth_bands,engine}.py`.
  Shift convention: `moving(p + d) == reference(p)` on the 60 m grid, `d = model.evaluate(row60, col60)`.
- Inputs arrive as plain arrays (the reader dataclass is being written in parallel in T-002 — do not import it).
- Rules: `CLAUDE.md` §4 (single interpolation, never mutate inputs, bad bands excluded).

## Files allowed to change (create)
- `backend/geocore/m3_coregistration/grid_build.py`
- `backend/geocore/m3_coregistration/fusion.py`
- `backend/tests/unit/test_m3_grid_fusion.py`
- (do NOT edit `__init__.py` — the orchestrator will add the exports)

## Interface to respect

```python
Transform = tuple[float, float, float, float, float, float]   # GDAL-order (a,b,c,d,e,f), north-up

# grid_build.py
@dataclass
class CoGridded:
    reference: np.ndarray      # (H60, W60) float32, NaN nodata — MSI band averaged to 60 m
    moving: np.ndarray         # (H60, W60) float32 — HSI synthetic band, bilinear to the same grid
    grid: CommonGrid           # from geocore.m3_coregistration.grid
    band: str                  # e.g. "B08"
    hsi_bands_used: list[int]  # indexes into the HSI cube averaged for the synthetic band
    clear_fraction: float      # finite in both / total

def build_common_grids(
    msi_band: np.ndarray, msi_transform: Transform, msi_crs: str,
    hsi_cube: np.ndarray, hsi_transform: Transform, hsi_crs: str,
    hsi_wavelengths_nm: np.ndarray, hsi_good: np.ndarray,
    bounds: tuple[float, float, float, float] | None = None,   # in msi_crs; default = msi extent
    band: str = "B08", resolution_m: float = 60.0,
    hsi_quality: np.ndarray | None = None, max_cloud_probability: float = 0.5,
) -> CoGridded
    # grid = common_grid_from_bounds(snap outward to resolution_m) in msi_crs.
    # reference = reproject(msi_band, Resampling.average). moving = synthesize_band(hsi_cube, λ, S2_BANDS[band]
    # centre/width, good) then reproject(Resampling.bilinear). HSI pixels with quality > max_cloud_probability → NaN
    # before resampling. NaN-aware (src_nodata=dst_nodata=nan).

# fusion.py
@dataclass
class FusionResult:
    path: Path; bands_json_path: Path; band_count: int; msi_band_count: int; hsi_band_count: int
    width: int; height: int; crs: str; size_bytes: int

def fuse_to_cog(
    out_path, *,
    msi: np.ndarray, msi_transform: Transform, msi_crs: str, msi_band_names: list[str], msi_wavelengths_nm: np.ndarray,
    hsi: np.ndarray, hsi_transform: Transform, hsi_crs: str, hsi_wavelengths_nm: np.ndarray, hsi_good: np.ndarray,
    hsi_fwhm_nm: np.ndarray | None,
    model: ShiftModel, grid60: CommonGrid,
    scale: int = 10_000, nodata: int = -9999, rows_per_block: int = 128,
    progress: ProgressCallback | None = None,
) -> FusionResult
    # Output grid = MSI 10 m grid. Bands = all MSI bands (copied, scaled) then ONLY the good HSI bands.
    # For each block of rows: 10 m pixel centres (x, y) in msi_crs → 60 m grid fractional (row60, col60)
    # → (dy, dx) = model.evaluate(row60, col60) → shifted point = grid60 transform at (col60+dx, row60+dy)
    # → pyproj (always_xy) to hsi_crs → fractional HSI pixel indexes via inverse hsi_transform
    # (pixel-centre convention: index = (coord - origin)/step - 0.5) → scipy.ndimage.map_coordinates(order=1,
    # cval=nan) per good band. NaN → nodata; values = round(ρ*scale) clipped to int16.
    # Write int16, tiled 512, DEFLATE predictor 2, PIXEL interleave, band descriptions, then a valid COG with
    # overviews (2,4,8,16 or AUTO). Prefer GDAL COG driver (rasterio.shutil.copy(..., driver="COG",
    # BLOCKSIZE=512, COMPRESS=DEFLATE, PREDICTOR=YES, OVERVIEWS=AUTO, INTERLEAVE=PIXEL if supported by the
    # installed GDAL — check rasterio.__gdal_version__ and fall back gracefully, documenting what you did)).
    # Stream: never hold the whole output in RAM (write block windows to a temp GTiff first).
    # Sidecar JSON (out_path stem + "_bands.json"): {crs, transform, width, height, scale, nodata,
    # bands: [{index (1-based), name, source "Sentinel-2"|"HSI", wavelength_nm, fwhm_nm|null}]}.
    # progress(0..1, "fusion", "Bloc i/n") monotonic, ends at 1.0.
```

## Acceptance criteria
- [ ] Synthetic test: MSI on a small UTM 29N grid (e.g. 10 m, 240×240) and an HSI cube on an EPSG:4326 grid
      (~60 m equivalent) generated from the SAME smooth analytic field f(x, y) (so values are predictable);
      `build_common_grids` gives reference ≈ moving (r > 0.95) and grid snapped to 60 m multiples.
- [ ] With an identity ShiftModel, fused HSI band ≈ f(x, y) at 10 m pixel centres (bilinear tolerance).
      With a translation model d = (dy, dx) on the 60 m grid, fused values ≈ f sampled at the point displaced by
      (dx*60 m east, −dy*60 m north)... i.e. verify the sign convention explicitly in the test.
- [ ] Bad HSI bands are absent; band order = MSI then good HSI; sidecar JSON matches band descriptions.
- [ ] Output opens with rasterio: dtype int16, nodata −9999, 512 blocks, overviews present, and
      `src.tags(ns="IMAGE_STRUCTURE").get("LAYOUT") == "COG"` when the COG driver is used.
- [ ] Cloudy HSI pixels (quality > threshold) are NaN in `moving`.
- [ ] Memory: rows_per_block respected (test with a small block size gives identical output to a large one).
- [ ] Tests < 30 s offline. Run ONLY: `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_m3_grid_fusion.py`
      and `.venv\Scripts\python.exe -m ruff check geocore/m3_coregistration tests/unit/test_m3_grid_fusion.py`
      (another agent edits other files concurrently).

## Notes (delegate fills in)
- Files changed:
  - `backend/geocore/m3_coregistration/grid_build.py` : grille commune calée vers
    l'extérieur, moyenne MSI, bande HSI synthétique FWHM limitée aux bonnes bandes,
    masque qualité avant reprojection bilinéaire, nodata NaN et fraction claire.
  - `backend/geocore/m3_coregistration/fusion.py` : composition du déplacement,
    changement de CRS et suréchantillonnage avant une seule interpolation bilinéaire
    des bandes HSI natives, écriture par blocs, COG et métadonnées JSON.
  - `backend/tests/unit/test_m3_grid_fusion.py` : 19 tests synthétiques hors ligne,
    dont signes des translations, modèle affine, limites mémoire par bloc,
    masquage nuageux, ordre des bandes, saturation int16, nodata et structure COG.
  - La présente section Notes uniquement ; aucun export dans `__init__.py` modifié.
- Commands run + result:
  - Depuis `backend`, avec `.venv\Scripts\python.exe` (aucune installation) :
    `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_m3_grid_fusion.py`.
    Premier passage : code de sortie 1, `1 failed, 17 passed, 199 warnings in 5.84s`.
    L'assertion MSI utilisait un arrondi float32 au lieu du float64 du calcul ; elle a
    été corrigée. Les opérations Affine dépréciées ont aussi été remplacées par les
    formules explicites nord-haut. Après ajout du test de compatibilité GDAL :
    **code de sortie 0, `19 passed, 1 warning in 4.70s`**. L'avertissement restant
    est `StarletteDeprecationWarning` à l'import de `fastapi.testclient` dans
    l'environnement partagé (utilisation de `httpx` dépréciée par Starlette).
  - `.venv\Scripts\python.exe -m ruff check geocore/m3_coregistration tests/unit/test_m3_grid_fusion.py`.
    Premier passage : code de sortie 1, un import Affine inutilisé ; import supprimé.
    Dernier passage : **code de sortie 0, `All checks passed!`**.
  - Aucun autre test/lint exécuté ; aucun paquet installé ; aucun commit/push.
  - COG : contrôle de `rasterio.__gdal_version__` ; `INTERLEAVE=PIXEL` explicite
    pour GDAL >= 3.11, sinon omission de cette option (PIXEL est la valeur imposée
    par les versions antérieures). Cette branche est testée en simulant 3.10.3.
    Les tests observent `LAYOUT=COG`, DEFLATE, prédicteur 2, blocs 512 et pyramides
    2/4/8/16 ; ces pyramides sont créées dans le GTiff temporaire même pour les
    petits rasters, puis conservées par le pilote COG.
- Open questions:
  - Aucune question bloquante. Les tuples `(a,b,c,d,e,f)` suivent les équations de
    `CommonGrid.transform` (ordre des coefficients Affine, et non `to_gdal()`).
    Les indices de centre utilisent toujours le décalage de 0.5 pixel.
  - Le masque qualité exclut également les probabilités non finies. Les fichiers
    de sortie existants sont refusés ; le GTiff temporaire est nettoyé automatiquement.

## Review (orchestrator fills in)
- Diff read: yes. The coordinate chain (10 m centre → 60 m grid → d(p) → shifted UTM → lon/lat → HSI index, ±0.5 px conventions) is correct, uses a single bilinear interpolation, and the COG is checked via LAYOUT=COG.
- **Perf bug found in the real run** (258 bands × 2267 × 2389): the temporary GTiff was PIXEL-interleaved and DEFLATE-compressed, so `build_overviews` decompressed every tile once per band (> 10 min on one core, cancelled). Orchestrator fix: BAND-interleaved temporary file with zlevel 1, GDAL_CACHEMAX 1 GB, NUM_THREADS=ALL_CPUS, and "cog" progress steps. The final COG is still PIXEL-interleaved. Test expectation updated for the new step name.
- Tests re-run: 107 passed. Decision: **accepted with orchestrator fix**. Codex B, one run.
