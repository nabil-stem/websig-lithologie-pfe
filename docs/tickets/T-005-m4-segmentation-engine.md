# T-005 — M4 engine: similarity, seeded region growing, Random Walker, geological filters, morphology, vectorisation, exports

- **Milestone:** J7–J8 (see `docs/CONTEXT.md` §8, `docs/decisions/ADR-001-swir-absorption-features.md`)
- **Assignee:** Codex (delegate) — reviewed by Claude
- **Status:** todo

## Goal
A pure, fully tested `geocore.m4_segmentation` package that turns a fused cube window
(`(B, H, W)` float reflectance, NaN nodata) + labelled seeds into a cleaned class map and
EPSG:4326 GeoJSON polygons, with the two propagation methods required by the spec and the
geological filters of ADR-001. No FastAPI/Celery/`app` imports, no file reading except in `export.py`.

## Context
- Prior naive SAM code (read-only): `../Phosphate_Detection_/src/segmentation.py` (`distance_angle_spectral`).
- Prior vectorisation helpers (read-only): `git -C .. show HEAD:backend/src/prj16/m4_segmentation/vectorize.py`.
- Existing module to reuse (do not modify): `geocore/m4_segmentation/spectral_features.py` (`FEATURES`, `band_depth`).
- Rules: `CLAUDE.md` §4 ("phosphate-compatible", thresholds are parameters, areas in projected CRS).

## Files allowed to change (create)
- `backend/geocore/m4_segmentation/{similarity,seeds,region_growing,random_walker,filters,morphology,vectorize,export}.py`
- `backend/geocore/m4_segmentation/__init__.py` (add re-exports; keep the existing docstring)
- `backend/tests/unit/test_m4_*.py`

## Interface to respect

```python
Transform = tuple[float, float, float, float, float, float]          # GDAL order, north-up
SeedsByClass = dict[str, list[tuple[int, int]]]                        # class → [(row, col), ...]

# similarity.py
def spectral_angle(cube: np.ndarray, ref: np.ndarray, band_mask: np.ndarray | None = None) -> np.ndarray  # rad, NaN where invalid
def weighted_distance(cube, ref, weights: np.ndarray | None = None, band_mask=None) -> np.ndarray       # RMS of weighted diff
def class_references(cube, seeds: SeedsByClass, band_mask=None) -> dict[str, np.ndarray]                 # nanmean of seed spectra

# seeds.py
@dataclass(frozen=True)
class Seed: lon: float; lat: float; class_name: str; source: Literal["click", "csv"] = "click"; id: str | None = None
def seeds_to_pixels(seeds: list[Seed], transform: Transform, crs: str, shape: tuple[int, int]
                    ) -> tuple[SeedsByClass, list[dict]]   # second item: rejected seeds with reason (outside / nodata)
def parse_seed_csv(text: str, default_class: str = "Phosphate") -> tuple[list[Seed], list[dict]]
    # Accept header variants (lon|longitude|x, lat|latitude|y, class|classe|lithologie, id|forage|name),
    # ; or , separators, decimal comma. Per-row errors [{line, error}] in French. Coordinates must be WGS84
    # (lon in [-180,180], lat in [-90,90]); if values look projected (|x| > 180) report an error that mentions
    # EPSG:26191 conversion is not supported yet.

# region_growing.py
def grow_regions(cube, seeds: SeedsByClass, *, threshold: float = 0.08, metric: Literal["sam", "weighted"] = "sam",
                 connectivity: Literal[4, 8] = 8, allowed: np.ndarray | None = None, band_mask=None,
                 max_pixels_per_class: int | None = None) -> tuple[np.ndarray, list[str]]
    # Simultaneous priority-queue seeded region growing: references = class_references (fixed, no drift);
    # pop lowest-distance frontier pixel; it joins its class if distance ≤ threshold and allowed; ties → lowest
    # distance wins; labels int16, 0 = unlabelled, class k ↔ class_names[k-1] (sorted names).

# random_walker.py
def random_walker_segment(cube, seeds: SeedsByClass, *, n_components: int = 10, beta: float = 130.0,
                          min_probability: float = 0.0, allowed=None, band_mask=None
                          ) -> tuple[np.ndarray, np.ndarray, list[str]]   # labels, max-probability map, names
    # PCA (numpy SVD on valid pixels, standardised) → skimage.segmentation.random_walker(channel_axis=-1, mode="cg_j"
    # or "bf" for small images). Needs ≥ 2 classes: else ValueError("Random Walker nécessite au moins deux classes
    # de graines"). Pixels not allowed / NaN are excluded (label −1 in the RW marker array). min_probability → 0.

# filters.py
def ndvi(red: np.ndarray, nir: np.ndarray) -> np.ndarray
def ndvi_exclusion(red, nir, threshold: float = 0.30) -> np.ndarray       # bool allowed (NDVI ≤ threshold, finite)
def band_depth_stack(cube, wavelengths_nm, keys: list[str]) -> dict[str, np.ndarray]
def validate_absorption(labels, class_names, cube, wavelengths_nm, seeds: SeedsByClass, *,
                        keys=("aloh_2205", "co3_2330", "fe3_900"), k_mad: float = 3.0, mad_floor: float = 0.005
                        ) -> tuple[np.ndarray, dict]
    # Seed-relative rule of ADR-001: per class, keep labelled pixels whose band depth is within
    # median_seed ± k·max(MAD·1.4826, mad_floor) for every key whose window is covered by valid bands
    # (skip keys without bands and say so). Returns filtered labels + stats {class: {key: {median, mad,
    # kept, removed}}, "skipped_keys": [...]}.
def phosphate_preset(cube, wavelengths_nm, *, t_co3: float = 0.08, t_aloh: float = 0.05) -> np.ndarray   # bool

# morphology.py
def smooth_labels(labels, *, opening_radius: int = 1, closing_radius: int = 1, min_area_px: int = 20,
                  fill_holes: bool = True) -> np.ndarray      # per class, classes never overwrite each other

# vectorize.py
def labels_to_geojson(labels, class_names, transform: Transform, crs: str, *, simplify_m: float = 0.0,
                      min_area_m2: float = 0.0, extra_properties: dict[str, dict] | None = None) -> dict
    # rasterio.features.shapes → shapely → (simplify, area filter in the projected CRS; if crs is geographic,
    # compute areas in the local UTM zone) → reproject to EPSG:4326 → FeatureCollection; properties:
    # class, code, area_ha, + extra_properties[class]. Also returns "summary": {class: {polygons, area_ha}}
    # as a foreign member of the FeatureCollection.

# export.py
def export_geojson(fc: dict, path) -> Path
def export_gpkg(fc: dict, path, layer: str = "lithologie") -> Path          # geopandas
def export_shapefile_zip(fc: dict, path) -> Path                            # .zip containing .shp/.shx/.dbf/.prj/.cpg
def export_mask_tif(labels, class_names, transform, crs, path) -> Path      # uint8, nodata 0, class names in tags
```

## Acceptance criteria
- [ ] Synthetic cube with 3 known "lithologies" (distinct spectral shapes, ±5 % brightness variation and noise,
      blocks + an isolated look-alike patch not connected to any seed): region growing labels each seeded block
      with ≥ 95 % accuracy, does NOT label the disconnected look-alike (connectivity), respects `allowed`.
- [ ] SAM is brightness-invariant (scaled spectrum → angle ≈ 0); weighted distance is not.
- [ ] Random Walker with 2+ classes reaches ≥ 90 % accuracy on the same scene; 1 class → the French ValueError.
- [ ] `validate_absorption` removes pixels whose CO₃ 2330 depth differs strongly from the seeds; keys without
      bands are reported in `skipped_keys`.
- [ ] NDVI exclusion masks a synthetic vegetated patch.
- [ ] `smooth_labels` removes specks < min_area, fills holes, never changes one class into another.
- [ ] GeoJSON: polygons in EPSG:4326 at the right place (check a known pixel corner), `area_ha` correct within 1 %
      for a UTM input; works for a geographic (EPSG:4326) input too.
- [ ] CSV parser: header variants, `;` + decimal comma, per-row errors, projected-coordinate error message.
- [ ] Exports open back with geopandas / rasterio; the zip contains the 5 shapefile parts.
- [ ] Tests < 40 s offline. Run `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_m4_*.py`
      and `.venv\Scripts\python.exe -m ruff check geocore/m4_segmentation tests/unit`.

## Notes (delegate fills in)

Implémentation par Codex le 2026-11-29, à relire par Claude. Aucun commit, aucune
installation, aucune modification hors du périmètre ci-dessous. Environnement utilisé :
`backend/.venv/Scripts/python.exe` ; `pyvenv.cfg` indique CPython 3.12.12.

Fichiers créés :
- `backend/geocore/m4_segmentation/similarity.py`
- `backend/geocore/m4_segmentation/seeds.py`
- `backend/geocore/m4_segmentation/region_growing.py`
- `backend/geocore/m4_segmentation/random_walker.py`
- `backend/geocore/m4_segmentation/filters.py`
- `backend/geocore/m4_segmentation/morphology.py`
- `backend/geocore/m4_segmentation/vectorize.py`
- `backend/geocore/m4_segmentation/export.py`
- `backend/tests/unit/test_m4_engine.py`
- `backend/tests/unit/test_m4_filters_seeds.py`
- `backend/tests/unit/test_m4_vector_export.py`

Fichiers modifiés : `backend/geocore/m4_segmentation/__init__.py` (réexports,
docstring conservée) et uniquement cette section Notes du ticket.
`spectral_features.py` reste inchangé et sa fonction `band_depth` est réutilisée.

Comportements vérifiés : SAM invariant à la luminosité, RMS pondérée, références
fixes, concurrence des fronts et égalités déterministes, connexité 4/8, limites de
surface, masques et nodata ; précision des trois blocs synthétiques ≥95 % pour la
croissance et ≥90 % pour Random Walker ; exclusion du sosie déconnecté par la
croissance ; PCA/SVD, probabilités, composantes sans graines, classes non consécutives
et scène constante ; règles MAD, fenêtres absentes, NDVI, preset optionnel ; lissage
sans remplacement des classes ; CSV français et coordonnées projetées rejetées ;
coins géographiques, surfaces UTM et entrée géographique, trous, simplification ;
relecture GeoJSON/GPKG/Shapefile/GeoTIFF et présence des cinq composants du ZIP.
Les fichiers d'export des tests sont temporaires, les données sont synthétiques.

Choix internes documentés dans le code : SAM par formule du demi-angle pour éviter
la perte de précision près de zéro ; graines valides conservées comme ancrages ;
conflits de classes au même pixel rejetés ; Random Walker par composante connexe,
scores PCA remis à l'échelle par un facteur commun, solveur `bf` jusqu'à 4096 pixels
actifs puis `cg_j`, tolérance `1e-8` ; statistiques de chaque creux calculées sur la
population initiale de la classe, MAD brute rapportée et facteur 1.4826 appliqué
pour la règle ; absence de profondeurs finies aux graines d'une fenêtre couverte
entraînant un rejet conservateur avec médiane/MAD nulles dans les statistiques.

Commandes de validation exécutées depuis `backend/` :

```powershell
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_m4_*.py
```

Résultat littéral : code de sortie 1, `ERROR: file or directory not found:
tests/unit/test_m4_*.py`, 1 avertissement en 0.00 s. PowerShell ne développe pas
ce joker pour Python. Sélection identique développée explicitement :

```powershell
$m4Tests = @(Get-ChildItem tests/unit/test_m4_*.py | ForEach-Object { $_.FullName }); .venv\Scripts\python.exe -m pytest -q -p no:cacheprovider @m4Tests
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider @((Get-ChildItem tests/unit/test_m4_*.py).FullName)
.venv\Scripts\python.exe -m ruff check geocore/m4_segmentation tests/unit
```

Résultats intermédiaires observés : premier pytest développé, 2 échecs / 33 réussites
(précision arccos près de zéro, corrigée) ; après ajout du test du solveur itératif,
1 échec / 35 réussites ; puis 36 réussites avec avertissements du solveur (corrigés
par la mise à l'échelle commune des scores PCA). Premier Ruff : 2 erreurs E501
dans les nouveaux fichiers, corrigées. Aucun autre périmètre de tests/lint exécuté.

Résultats finaux après la dernière modification du code :
- pytest avec développement explicite du joker : code 0,
  **`36 passed, 1 warning in 1.81s`** ; l'unique avertissement est le
  `StarletteDeprecationWarning` existant de `fastapi/testclient.py`, chargé par
  `tests/conftest.py`. Aucun avertissement du moteur M4.
- Ruff, commande ci-dessus : code 0, **`All checks passed!`**.

Lectures de référence : AGENTS.md, CLAUDE.md, CONTEXT.md, ADR-001 et le ticket ;
`../Phosphate_Detection_/src/segmentation.py` lu sans modification.
`git -C .. show HEAD:backend/src/prj16/m4_segmentation/vectorize.py` a d'abord
échoué pour propriété Git différente ; lecture réussie avec l'exception limitée à
la commande, sans modifier la configuration Git :

```powershell
git -c safe.directory='C:/Users/NABIL/OneDrive/Documents/projects/Projet Info CI1A EMINES' -C .. show HEAD:backend/src/prj16/m4_segmentation/vectorize.py
```

Questions et limites à valider par l'orchestrateur :
- `seeds_to_pixels(seeds, transform, crs, shape)` ne reçoit ni cube ni masque de
  nodata : impossible d'y détecter un pixel raster nodata avec cette seule signature.
  Signature conservée ; rejets `outside` à la conversion, graines nodata exclues
  dans les deux moteurs, erreur si une classe n'a plus aucune graine valide.
  Une éventuelle évolution de l'interface appartient à Claude.
- L'interface des filtres ne fournit ni capteur ni FWHM : pour un tenseur fusionné,
  l'appelant doit sélectionner les bandes HSI avant les règles d'absorption afin de
  ne pas mélanger B11/B12 aux fenêtres HSI. Les fenêtres hors couverture sont ignorées
  et rapportées ; le preset retourne faux si une fenêtre obligatoire manque.
- Les seuils NDVI/SWIR restent configurables et proposés, à confirmer avec
  l'encadrant selon ADR-001 ; le preset signifie « phosphate-compatible ».

## Review (orchestrator fills in)
- Diff read: region growing (fixed references, single heap, other classes' anchors protected, connectivity) and `validate_absorption` (ADR-001 seed-relative rule, MAD×1.4826 with a floor) are correct.
- Caveat for the UI/docs: with fewer than ~5 seeds per class the MAD is ~0, so the floor (0.005) sets the tolerance (±0.015 band depth, strict on noisy EMIT). Recommend ≥ 5 seeds per class and expose k/floor.
- Tests re-run: whole suite 107 passed. Decision: **accepted**. Codex, one run, launched in parallel with T-002/T-003.
