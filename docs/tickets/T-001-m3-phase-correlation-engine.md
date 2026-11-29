# T-001 — M3 engine: weighted phase correlation, windows, robust filter, model selection

- **Milestone:** J2 (see `docs/CONTEXT.md` §8)
- **Assignee:** Codex (delegate) — reviewed by Claude (orchestrator)
- **Branch / worktree:** same working tree, disjoint files only
- **Status:** in progress

## Goal
A pure-NumPy, fully tested `geocore.m3_coregistration` package that takes two co-gridded
2-D arrays (reference = Sentinel-2 synthetic band on the 60 m common grid, moving = HSI
synthetic band on the same grid) and returns a validated shift model, the corrected moving
image, the per-window measurements and a JSON-serialisable report including a **hold-out RMSE**.
No file I/O, no rasterio, no FastAPI/Celery imports in this ticket.

## Context
- Port and clean up `../Phosphate_Detection_/src/recalage.py` lines 61–69 (`caler`), 215–406
  (`preparer`, `blanchir`, `correlation_de_phase`, `mesurer_fenetres`, `filtrer`, `ajuster`,
  `evaluer`, `rmse`, `corriger`, `recaler_emit_s2` minus the file I/O). Read-only: do NOT edit that folder.
- Method and validated numbers: `docs/CONTEXT.md` §4.1. Rules: `CLAUDE.md` §4–5.
- English identifiers, French docstrings optional. Units in names (`_px`, `_m`).

## Files allowed to change (create)
- `backend/geocore/m3_coregistration/__init__.py` (re-export the public API)
- `backend/geocore/m3_coregistration/grid.py`
- `backend/geocore/m3_coregistration/synth_bands.py`
- `backend/geocore/m3_coregistration/phase_corr.py`
- `backend/geocore/m3_coregistration/windows.py`
- `backend/geocore/m3_coregistration/model.py`
- `backend/geocore/m3_coregistration/engine.py`
- `backend/tests/unit/test_m3_*.py` (any number of files)
- `backend/tests/unit/m3_synthetic.py` (synthetic scene helpers, optional)

## Interface to respect

```python
# Convention (document it in every docstring that returns a shift):
# a shift d = (dy, dx) in pixels means  moving(row + dy, col + dx) == reference(row, col).
# apply_shift(moving, model) samples moving at p + d(p) and therefore returns an image aligned
# on reference. Positive dy = moving is displaced towards larger row indices (south).

ProgressCallback = Callable[[float, str, str], None]   # (progress 0..1, step, message)

# grid.py
def snap_bounds(bounds: tuple[float, float, float, float], step: float) -> tuple[float, float, float, float]
@dataclass(frozen=True)
class CommonGrid:            # north-up grid
    crs: str; x_min: float; y_max: float; resolution_m: float; width: int; height: int
    @property
    def transform(self) -> tuple[float, float, float, float, float, float]  # GDAL-style (a,b,c,d,e,f) affine coefficients
def common_grid_from_bounds(bounds_projected, crs: str, resolution_m: float = 60.0) -> CommonGrid

# synth_bands.py
S2_BANDS: dict[str, tuple[float, float, int]]  # name -> (center_nm, width_nm, native_res_m); B02..B12 as in recalage.py
def synthesize_band(cube: np.ndarray, wavelengths_nm: np.ndarray, center_nm: float, width_nm: float,
                    good: np.ndarray | None = None) -> np.ndarray
    # cube (B, H, W) → mean (nanmean) of the good bands with |λ − center| <= width/2. Raise ValueError if none.

# phase_corr.py
def prepare(image: np.ndarray) -> np.ndarray            # NaN → mean, remove mean, Hann window
def whiten(image: np.ndarray, fc: float = 0.15) -> np.ndarray   # unit amplitude × Gaussian low-pass
def phase_correlation(reference, moving, fc: float | None = 0.15, upsample: int = 100) -> tuple[float, float, float]
    # returns (dy, dx, quality); fc=None → unweighted (no whitening/low-pass) for comparison tests

# windows.py
def measure_windows(reference, moving, size_px=128, stride_px=64, fc=0.15, upsample=100,
                    min_valid=0.95, progress: ProgressCallback | None = None) -> pd.DataFrame
    # columns: row_center_px, col_center_px, valid_fraction, dy_px, dx_px, quality, r (NaN when not measured)
def filter_windows(m: pd.DataFrame, r_min=0.5, mad_k=3.0, mad_floor_px=0.02) -> pd.Series  # bool, reliable

# model.py
@dataclass
class ShiftModel:
    kind: Literal["translation", "affine"]
    coef_dy: np.ndarray; coef_dx: np.ndarray      # affine: c0 + c1*col/100 + c2*row/100 (keep the /100 scaling)
    def evaluate(self, rows, cols) -> tuple[np.ndarray, np.ndarray]
def fit_model(m: pd.DataFrame, kind) -> ShiftModel
def residual_rmse_px(model: ShiftModel, m: pd.DataFrame) -> float
def select_model(reliable: pd.DataFrame, min_gain=0.20, min_windows=10) -> tuple[ShiftModel, dict]
    # dict: {"translation_residual_px", "affine_residual_px", "affine_gain_pct", "chosen", "reason"}
def apply_shift(image: np.ndarray, model: ShiftModel) -> np.ndarray   # bilinear map_coordinates, NaN outside
def rmse_px(dy, dx) -> float

# engine.py
@dataclass
class RegistrationResult:
    model: ShiftModel
    corrected: np.ndarray
    measurements: pd.DataFrame       # with a boolean "reliable" column and "split" column ("fit"/"holdout")
    report: dict                     # JSON-serialisable (floats, ints, str, lists, dicts only)
def register_grids(reference, moving, *, resolution_m: float, fc=0.15, size_px=128, stride_px=64,
                   upsample=100, min_valid=0.95, r_min=0.5, mad_k=3.0, min_gain=0.20,
                   holdout: bool = True, progress: ProgressCallback | None = None) -> RegistrationResult
```

`report` keys (English, units explicit):
```
method: {algorithm, fc_cycles_per_px, window_px, stride_px, upsample, min_valid, r_min, mad_k}
convention: "shift d means moving(p + d) == reference(p); dy>0 = south, dx>0 = east (pixels)"
grid: {rows, cols, resolution_m}
windows: {total, measured, reliable, rejected}
model: {kind, coef_dy, coef_dx, selection: <select_model dict>}
shift_at_center: {dy_px, dx_px, north_m (= -dy*res), east_m (= dx*res), std_error_m}
rmse: {before_px, after_px, before_m, after_m, windows_compared}   # same definition as recalage.py
holdout: {fit_windows, holdout_windows, holdout_residual_px, holdout_residual_m} | null
correlation_mean: {before, after}
limitations: [ "RMSE = dispersion of per-window phase-correlation shifts, not check-point accuracy", ... ]
```
Hold-out split: deterministic checkerboard on the window grid —
`((row_index + col_index) % 2 == 0)` → fit, else holdout (indices of the window in the sliding
grid). The holdout residual is the RMSE of (measured − model prediction) on holdout windows for
a model fitted on fit windows only (same kind as the chosen model). If fewer than 3 reliable
windows on either side, `holdout` is null and a limitation string explains why.
Progress: call `progress` with monotonic non-decreasing values, steps "windows_before",
"model", "correction", "windows_after", ending with 1.0.

## Acceptance criteria
- [ ] Synthetic textured scene (e.g. Gaussian-filtered noise, 384×384) shifted by a known
      sub-pixel (dy, dx) with noise σ = 0.01: `register_grids` recovers the shift with error
      ≤ 0.05 px and picks "translation".
- [ ] Sign convention test: known shift d → `phase_correlation` returns +d; `apply_shift`
      output matches the reference (NCC > 0.99 on the interior).
- [ ] Weighted (fc 0.15) beats unweighted (fc=None) on a noisy aliased case (median over ≥ 5 seeds).
- [ ] A linearly varying shift field (affine) is detected: `select_model` chooses "affine" with gain > 20 %.
- [ ] Injected outlier windows (corrupted patches) are rejected by `filter_windows`.
- [ ] Windows with valid fraction < `min_valid` are not measured (NaN in dy_px).
- [ ] `synthesize_band` averages only good bands in the window; raises if none.
- [ ] `snap_bounds((686941, 3608701, 734639, 3648539), 60)` == `(686940, 3608700, 734640, 3648540)`.
- [ ] `json.dumps(result.report)` works; holdout block present on the 384×384 case.
- [ ] Progress callback is monotonic and ends at 1.0.
- [ ] Whole test file runs in < 30 s; `ruff check backend` clean; existing tests still pass.

## Test command
```powershell
cd backend
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m ruff check .
```

## Notes (delegate fills in)
- Files changed:
  - `backend/geocore/m3_coregistration/__init__.py` : réexport de l'API publique.
  - `backend/geocore/m3_coregistration/grid.py` : bornes arrondies et grille commune.
  - `backend/geocore/m3_coregistration/synth_bands.py` : bandes S2B synthétiques,
    moyenne des seules bandes bonnes dans la FWHM, conservation des pixels NaN.
  - `backend/geocore/m3_coregistration/phase_corr.py` : Hann, blanchiment et passe-bas
    gaussien, corrélation subpixel selon la convention `moving(p + d) == reference(p)`.
  - `backend/geocore/m3_coregistration/windows.py` : mesures glissantes, validité,
    corrélation et filtre robuste MAD avec plancher de 0,02 px.
  - `backend/geocore/m3_coregistration/model.py` : translation/affine par moindres
    carrés, sélection parcimonieuse et correction bilinéaire en une interpolation.
  - `backend/geocore/m3_coregistration/engine.py` : orchestration en mémoire,
    progression monotone, rapport JSON et validation hold-out en damier.
  - `backend/tests/unit/test_m3_engine.py` : tests synthétiques hors ligne couvrant
    les critères d'acceptation, les données manquantes et les cas dégénérés.
  - Présente section Notes uniquement ; aucune modification de l'interface du ticket.
- Commands run + result:
  - Environnement vérifié depuis `backend/` : `.venv\Scripts\python.exe --version`
    → `Python 3.12.12`. Aucun paquet installé.
  - Depuis `backend/`, `.venv\Scripts\python.exe -m pytest -q` : première exécution
    `32 passed, 2 warnings in 22.13s` ; dernière exécution après revue et ajout du
    signal replié au-delà de Nyquist : **`32 passed, 2 warnings in 3.12s`**, code 0.
  - Les deux avertissements : `StarletteDeprecationWarning` pour l'utilisation
    de httpx par TestClient, et `PytestCacheWarning` car Windows refuse la création
    du cache `backend/.pytest_cache/v/cache`. Aucun échec de test.
  - Depuis `backend/`, `.venv\Scripts\python.exe -m ruff check .` : dernière
    exécution **`All checks passed!`**, code 0. Les contrôles intermédiaires ont
    identifié un double docstring dans `__init__.py` et deux lignes de test trop
    longues ; ces problèmes ont été corrigés avant les contrôles finaux.
  - Référence `../Phosphate_Detection_/src/recalage.py` consultée en lecture seule.
    Centres S2B et largeurs B04/B08 conservés ; autres FWHM tirées du tableau
    officiel ESA SNAP cité dans `synth_bands.py`.
  - Contrôles scientifiques observés : erreur de décalage ≤ 0,05 px, NCC intérieur
    > 0,99, avantage médian de la pondération sur 7 graines avec bruit et repliement,
    sélection affine sur champ linéaire, rejet des fenêtres corrompues, hold-out
    calculé avec un modèle ajusté exclusivement sur les fenêtres « fit », JSON
    sérialisable avec `allow_nan=False`. Suite complète en moins de 30 s.
- Open questions:
  - Aucune question bloquante. Les fenêtres sans texture restent non mesurées ;
    l'absence de fenêtre fiable provoque une `ValueError` explicite. Un ajustement
    affine non contraint conserve la translation et explique ce choix. Un hold-out
    insuffisant ou non contraint est `null` avec une limitation explicite.
  - Le RMSE reste une dispersion de décalages par fenêtre, pas une précision sur
    points de contrôle. Les fenêtres se recouvrent : le hold-out ne constitue pas
    une vérité terrain indépendante. Ces limites figurent dans le rapport.
  - Aucun commit ni push effectué.

## Review (orchestrator fills in)
- Diff read: yes. All 7 modules were reviewed against `recalage.py`. The sign convention, sequential 3-MAD filter (0.02 px floor), `/100` affine scaling, before/after RMSE definition and progress ranges are faithful. Only the files listed in the ticket were touched.
- Tests re-run: `pytest -q`: 32 passed; `ruff`: clean (2026-11-29).
- Real-data check (`grille60_*_b08.tif` from `../Phosphate_Detection_/data/processed`), 0.9 s: 99 windows / 70 measured / 70 reliable; shift at centre dy +0.117 px, dx +0.0094 px (−7.02 m N, +0.57 m E, ±2.55 m); RMSE 0.3731 → 0.3549 px (22.39 → 21.29 m, 69 windows); r 0.9233 → 0.9247; translation kept (affine gain 3.6 %). This is **identical to `rapport_recalage.json`**. New hold-out residual: 0.323 px (19.4 m), 36 fit / 34 hold-out windows.
- Scientific rules §4 checked: yes (convention documented, limitations in the report, no raw data mutated).
- Decision: **merged (accepted)**. Delegated to Codex CLI 0.171 (model gpt-6.1-sol), one run.
