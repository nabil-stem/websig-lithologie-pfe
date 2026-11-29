# T-002 — geocore.io readers (EMIT L3, Sentinel-2 L2A SAFE, scene GeoTIFF) + real fixtures

- **Milestone:** J1 (see `docs/CONTEXT.md` §6 and §8)
- **Assignee:** Codex A (delegate) — reviewed by Claude
- **Status:** in progress — runs IN PARALLEL with T-003 (other agent) and T-004 (Claude): touch only your files

## Goal
Pure functions (no FastAPI/Celery/`app` imports inside `geocore`) that read the raw products we
have on disk, clip them to a bounding box, and write **prepared scenes** in the PFE 1 → PFE 2
hand-off format (`data/interim/<scene_id>/reflectance.tif` + `manifest.json` validated by
`app.schemas.scene.SceneProduct`). A CLI script builds the real Khouribga fixtures.

## Context (read-only references)
- Real files: EMIT `../Phosphate_Detection_/data/raw/emit/EMIT_L3_RFL_002_20220819T140214.nc` (985 MB:
  read by slicing, never load the whole cube); Sentinel-2 SAFE tiles in `C:\S2\` — note the
  nested layout `C:\S2\<NAME>.SAFE\<NAME>.SAFE\GRANULE\L2A_*\IMG_DATA\R10m|R20m|R60m\T29SPS_20220819T110619_B04_10m.jp2`,
  SCL is `*_SCL_20m.jp2`, metadata `MTD_MSIL2A.xml` holds `BOA_ADD_OFFSET` (−1000) and `BOA_QUANTIFICATION_VALUE` (10000).
- EMIT NetCDF: dims `bands=285, lat=1982, lon=2115`; vars `reflectance (bands, lat, lon) f4, _FillValue −9999`,
  `lat`, `lon` (pixel centres, lat descending), group `sensor_band_parameters/{wavelengths, fwhm, good_wavelengths (u1)}`,
  group `masks/cloud_probability (lat, lon)`.
- Prior code to learn from (read-only): `../Phosphate_Coregistration/src/phosphate_coreg/preparation.py::load_emit_l3`,
  `../Phosphate_Detection_/src/recalage.py::mosaique_reflectance`, `transformation_emit`.
- Contract: `backend/app/schemas/scene.py` (do not edit). Rules: `CLAUDE.md` §4–5.

## Files allowed to change (create)
- `backend/geocore/io/__init__.py` (re-exports)
- `backend/geocore/io/emit.py`, `backend/geocore/io/sentinel2.py`, `backend/geocore/io/scene.py`
- `backend/scripts/make_fixtures.py`
- `data/aoi/sites.json` (versioned; small)
- `backend/tests/unit/test_io_*.py`

## Interface to respect

```python
# geocore/io/__init__.py exports all of the below.
Transform = tuple[float, float, float, float, float, float]   # GDAL-order affine (a,b,c,d,e,f) like CommonGrid.transform

@dataclass
class RasterStack:
    data: np.ndarray            # float32 (B, H, W), NaN = nodata, reflectance as a fraction (0..1)
    transform: Transform        # north-up
    crs: str                    # "EPSG:4326" | "EPSG:32629" ...
    band_names: list[str]
    wavelengths_nm: np.ndarray  # (B,)
    fwhm_nm: np.ndarray | None  # (B,)
    good: np.ndarray            # bool (B,)
    quality: np.ndarray | None  # (H, W): EMIT cloud_probability (float) | Sentinel-2 SCL (uint8)

# emit.py
def read_emit_l3(path, bbox_wgs84: tuple[float, float, float, float], margin_deg: float = 0.01) -> RasterStack
    # Slice lat/lon indexes covering bbox ± margin, read only that hyperslab. Native EPSG:4326 grid
    # (NO resampling), transform from pixel centres (half-pixel shift). band_names "emit_b001".. .
    # _FillValue/-9999 → NaN. good from good_wavelengths == 1. quality = cloud_probability.

# sentinel2.py
S2_NATIVE_RES: dict[str, int]   # B02,B03,B04,B08 → 10 ; B05,B06,B07,B8A,B11,B12 → 20 ; SCL → 20
S2_FUSION_BANDS = ["B02","B03","B04","B08","B05","B06","B07","B8A","B11","B12"]
def find_band_files(safe_root, band: str, resolution_m: int | None = None) -> list[Path]   # all tiles, recursive
def read_boa_offsets(safe_root) -> tuple[float, float]   # (offset, quantification), defaults (-1000, 10000)
def read_s2_l2a(safe_root, bounds: tuple[float, float, float, float], crs: str = "EPSG:32629",
                bands: list[str] = S2_FUSION_BANDS, resolution_m: float = 10.0) -> RasterStack
    # Mosaic every tile (rasterio.merge) on the output grid = bounds snapped outward to resolution_m;
    # 20 m bands → 10 m by NEAREST (exact 2×2 replication, no new values). ρ = (DN + offset) / quantif;
    # DN == 0 → NaN. quality = SCL on the same grid (nearest). wavelengths from geocore.m3_coregistration.S2_BANDS.
    # If several SAFE folders sit under safe_root, mosaic them all.

# scene.py
def write_scene(out_dir, scene_id: str, stack: RasterStack, *, sensor: str, kind: str, acquired_at: str,
                roi_geojson: dict, data_dir) -> Path
    # writes out_dir/scene_id/reflectance.tif (float32, nodata -9999, tiled 256, DEFLATE predictor 3,
    # band descriptions = band_names), quality.tif if stack.quality is not None, and manifest.json
    # with keys exactly matching SceneProduct (raster_path / quality_mask_path RELATIVE to data_dir,
    # posix separators, checksum_sha256 of reflectance.tif). Returns the manifest path.
def read_scene(manifest: dict, data_dir, bounds: tuple | None = None, bounds_crs: str | None = None) -> RasterStack
    # Reads a prepared scene back (optionally a window covering bounds), NaN for nodata, good/wavelengths from manifest.
```

`data/aoi/sites.json`:
```json
{
  "khouribga": {"name": "Ouled Abdoun — AOI complète", "bbox": [-7.0, 32.6, -6.5, 32.95], "date": "2022-08-19"},
  "khouribga-center": {"name": "Khouribga — zone de développement", "bbox": [-6.95, 32.66, -6.70, 32.86], "date": "2022-08-19"},
  "khouribga-demo": {"name": "Khouribga — mini ROI (trop petite pour fenêtres 128 px)", "bbox": [-6.85, 32.75, -6.80, 32.80], "date": "2022-08-19"}
}
```

`backend/scripts/make_fixtures.py` CLI (argparse):
`--site khouribga-center --emit PATH.nc --s2-safe-dir C:\S2 --data-dir ../data [--crs EPSG:32629]` →
writes `emit_20220819T140214_<site>` (sensor EMIT, kind hsi, acquired_at from `time_coverage_start`) and
`s2b_20220819T110619_<site>` (sensor SENTINEL2, kind msi), validates each manifest with
`app.schemas.scene.SceneProduct` (import allowed in the script only), prints shapes, sizes, finite fractions.

## Acceptance criteria
- [ ] Offline tests with **tiny synthetic inputs created in tmp_path**: a NetCDF mimicking the EMIT structure
      (netCDF4, groups included, lat descending); a fake SAFE tree with two overlapping tiles written as GeoTIFFs
      **named `*.jp2`** (GDAL opens by content) plus an `MTD_MSIL2A.xml` with the offset tags.
- [ ] EMIT: hyperslab equals the expected sub-array; transform puts pixel centres exactly on lat/lon; fill → NaN; good mask.
- [ ] S2: mosaic of two tiles covers the union; 20 m band replicated 2×2 on the 10 m grid; offset/quantification applied; DN 0 → NaN.
- [ ] `write_scene` → `read_scene` round trip preserves values (float32), band names, transform, CRS; manifest validates with SceneProduct; paths relative + posix.
- [ ] Tests run in < 20 s, no network, no real data. Real-data test optional, marked `@pytest.mark.realdata` and skipped when files are absent.
- [ ] Run ONLY: `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_io_*.py` and
      `.venv\Scripts\python.exe -m ruff check geocore/io scripts tests/unit` (another agent edits other files concurrently).
- [ ] Then actually run the script on the real data for `khouribga-center` and paste its output in Notes.

## Notes (delegate fills in)
- Travail effectué par Codex A ; revue laissée à Claude. Aucune installation, aucun commit.
- Files changed:
  - `backend/geocore/io/__init__.py`
  - `backend/geocore/io/emit.py`
  - `backend/geocore/io/sentinel2.py`
  - `backend/geocore/io/scene.py`
  - `backend/scripts/make_fixtures.py`
  - `data/aoi/sites.json`
  - `backend/tests/unit/test_io_emit.py`
  - `backend/tests/unit/test_io_sentinel2.py`
  - `backend/tests/unit/test_io_scene.py`
  - La présente section Notes uniquement dans ce ticket.
- Implémentation : lecture EMIT par hyperslab natif, mosaïque de toutes les tuiles SAFE par
  `rasterio.merge`, réplication au plus proche des bandes à 20 m et du SCL, calibration BOA XML,
  scènes GeoTIFF float32 compressées avec checksum et chemins relatifs POSIX, relecture par fenêtre
  et CLI de génération/validation. Les bandes EMIT déclarées mauvaises sont NaN conformément à
  `CLAUDE.md` §4 ; le masque de probabilité nuageuse est conservé séparément.
- Convention affine : coefficients `(a,b,c,d,e,f)` identiques à `CommonGrid.transform`, soit
  `x=a*col+b*row+c`, `y=d*col+e*row+f` (et non l'ordre de `Affine.to_gdal()`).
- Commands run + result (depuis `backend`, Python **3.12.12** de `.venv`) :
  - Commande pytest littérale du ticket :
    `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_io_*.py`.
    Échec : `ERROR: file or directory not found: tests/unit/test_io_*.py`,
    `1 warning in 0.00s` ; PowerShell ne développe pas ce joker pour l'exécutable Python.
  - Même sélection, avec développement explicite du joker par PowerShell :
    `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider (Get-ChildItem -Path tests/unit/test_io_*.py -File | ForEach-Object { $_.FullName })`.
    Premier passage : `18 passed, 4 warnings in 2.43s`.
    Dernier passage, après suppression des avertissements d'opérateur affine dans nos tests :
    **`18 passed, 1 warning in 2.33s`**, code de sortie **0**.
    L'avertissement restant vient de `fastapi/testclient.py` chargé par le `conftest.py` existant :
    `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.`
    Aucun paquet installé ni fichier partagé modifié.
  - `.venv\Scripts\python.exe -m ruff check geocore/io scripts tests/unit` :
    premier passage `Found 2 errors.` (deux E501 dans nos fichiers, corrigés) ; les deux passages
    suivants donnent **`All checks passed!`**, code de sortie **0**.
    Aucun autre périmètre de tests/lint exécuté.
  - Génération réelle demandée, code de sortie **0** :

    ```powershell
    .venv\Scripts\python.exe scripts/make_fixtures.py --site khouribga-center --emit '../../Phosphate_Detection_/data/raw/emit/EMIT_L3_RFL_002_20220819T140214.nc' --s2-safe-dir 'C:\S2' --data-dir ../data --crs EPSG:32629
    ```

    Sortie exacte :

    ```text
    emit_20220819T140214_khouribga-center: shape=(285, 400, 491), size_bytes=56832494, finite_fraction=0.726703, good_bands=248, manifest=valide
      C:\Users\NABIL\OneDrive\Documents\projects\Projet Info CI1A EMINES\projet final\data\interim\emit_20220819T140214_khouribga-center\manifest.json
    s2b_20220819T110619_khouribga-center: shape=(10, 2267, 2389), size_bytes=104783674, finite_fraction=1.000000, good_bands=10, manifest=valide
      C:\Users\NABIL\OneDrive\Documents\projects\Projet Info CI1A EMINES\projet final\data\interim\s2b_20220819T110619_khouribga-center\manifest.json
    ```

    Chaque dossier contient `reflectance.tif`, `quality.tif`, `manifest.json` ; les produits générés
    restent dans `data/interim/`, déjà ignoré par Git. Les sources réelles sont restées en lecture
    seule. `size_bytes` est la taille totale des trois fichiers du dossier.
- Open questions: aucune question bloquante. Le contrat scalaire de `read_boa_offsets` implique
  une calibration uniforme ; des offsets/quantifications contradictoires sont rejetés explicitement.

## Review (orchestrator fills in)
- Diff read: yes. The EMIT transform origin is the top edge (lat descending, half-pixel shift), it reads a hyperslab only, and bad bands become NaN. S2: every tile is mosaicked, 20 m→10 m by nearest, BOA offsets are read from MTD XML.
- Note: transform tuples use rasterio Affine order (a,b,c,d,e,f), consistent with CommonGrid. The ticket said "GDAL order"; the wording is fixed in CLAUDE.md §4.
- Tests re-run: whole suite 107 passed (2026-11-29). Real fixtures for `khouribga-center` exist (EMIT 285×400×491, 72.7 % finite: swath gap; S2 10×2267×2389).
- Decision: **accepted**. Codex A, one run. (The literal `test_io_*.py` glob does not expand in PowerShell; use explicit paths.)
