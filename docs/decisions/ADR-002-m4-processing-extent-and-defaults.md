# ADR-002 — M4: processing extent, memory budget and field-calibrated defaults

- **Status:** accepted (defaults to re-calibrate with OCP ground truth) · 2026-11-29
- **Code:** `backend/geocore/io/cube.py`, `backend/app/worker/tasks/m4_tasks.py`, `backend/app/schemas/segmentation.py`

## Context
The fused cube for the Khouribga development area is 258 bands × 2267 × 2389 (≈ 5.6 GB as float32).
M4 is for *generating local ground truth around seeds* (weak supervision), not for classifying the
whole basin in one pass. Geologists also need parameters they can reason about (degrees, hectares)
and outputs that open cleanly in their GIS.

## Decisions
1. **Window around the seeds:** seeds bounding box + `margin_m` (default 1.5 km), clipped to the cube.
2. **Pixel budget:** if the window exceeds `max_pixels` (default 400 000), read it decimated via the
   COG overviews (×2, ×4, …). The report gives the effective resolution and a warning appears in the UI.
   Similarity uses only the HSI bands (Sentinel-2 bands are used only for NDVI).
3. **Order of operations:** NDVI exclusion acts as an *allowed* mask **before** propagation (vegetation
   is never grown into). Next comes the SWIR absorption validation (ADR-001), then morphology with a
   minimum mapping unit in hectares, then vectorisation. Each stage's pixel count is reported per class.
4. **Seeds that cannot be used** (outside the cube, no HSI data, vegetated) are **rejected with a reason**,
   never silently dropped. Classes with < 5 usable seeds produce a warning (MAD statistics unstable).
5. **Defaults calibrated on the real cube** (region growing, demonstration seeds chosen by spectral
   criteria, window 5.5 × 5.3 km at 10 m, 248 HSI bands, 13 s per run in Docker):

   | SAM threshold | Window labelled | Phosphate-compatible | Class mean SAM |
   |---|---|---|---|
   | 2° | 37 % | 64 ha | 0.8–1.4° |
   | **3° (default)** | **49 %** | **186 ha** | **1.0–1.7°** |
   | 5° | 66 % | 227 ha | 1.2–2.4° |

   Arid Khouribga surfaces are spectrally very similar, so 5° is too greedy for ground-truth generation.
   Recommended range: **2–4°**.
6. **SWIR MAD floor = 0.01** (tolerance ±0.03 in band depth). EMIT band-depth noise is about 0.01–0.02.
   The 0.005 floor rejected valid pixels of a class.
   Real data: the CO₃ 2330 nm depth separates the demonstration classes clearly (median 0.104
   "carbonate" vs 0.029 "phosphate-compatible"). On the synthetic test scene, a carbonate-rich phosphate
   bed annexed by SAM alone is removed by the CO₃ check.
7. **Shapefile export** uses explicit ≤ 10-character French fields (`classe`, `surf_ha`, `sam_deg`, `couleur`)
   so the attributes are readable in QGIS/ArcGIS. GeoPackage keeps the full names.
8. **Drill-hole CSV** is accepted in WGS 84, **Merchich / Lambert Nord Maroc (EPSG:26191)**, Lambert Sud
   (EPSG:26192) or UTM 29N. It handles `;` or `,`, decimal commas and CP-1252 files saved by Excel. Errors
   are reported per line in French.

## Visual review of the real run (E2E screenshot, demonstration seeds)
- "Carbonate" covers the striped backfilled strips: at Khouribga these are mostly **spoil heaps (verses)** of
  carbonate overburden. The signal is right, but the class must be named by field knowledge (« Stériles / verses »).
- "Phosphate-compatible" covers the processing area and stockpiles. Plausible, but not an in-place unit.
- "Marl" became a single 695 ha polygon: the real Al-OH signal is weak (p95 depth 0.023). This class needs
  tighter seeds or a lower SAM threshold. It is a target for the calibration (QUESTIONS_ENCADRANT A1).

## Consequences / open points
- The demonstration seeds are **not** geological ground truth. The defaults must be re-calibrated with OCP
  drill holes or mapped outcrops (precision/recall per lithology).
- Region growing is pure Python (heap). It handles 300k px in a few seconds. For windows > 1 M px, a
  compiled implementation would be needed (not required for local ground-truth generation).
