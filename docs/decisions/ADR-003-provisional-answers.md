# ADR-003 — Provisional answers to the supervisor questions (best-supported defaults)

- **Status:** accepted as *provisional* · 2026-11-29 · to replace with the supervisor's answers
  (`docs/QUESTIONS_ENCADRANT.md`). Every value is a parameter, saved in each job's `params`.
- **Principle:** while waiting, use the answer best supported by published practice and say so in the
  UI and reports, never a hidden guess.

| # | Question | Provisional answer | Basis | Implemented in |
|---|---|---|---|---|
| A1 | Ground truth | **None available publicly**. The calibration tool is ready; meanwhile the defaults below are justified by literature and real-data sensitivity, and outputs are labelled « compatible ». | OCP geological map not public; ScienceBase / USGS spectral library behind a bot challenge (not bypassed) | `scripts/calibrate_m4.py`, wording in UI |
| A3 | Validity date | Use **same-day pairs** (Khouribga 19/08/2022, Benguerir 27/11/2023); ground truth must match ± a few months | Mine fronts move quickly; image pairs chosen by the app's ranking | `/api/data/search` pairs |
| A5 | Lab spectra | Use published absorption positions (ADR-001); spectral-library matching deferred | USGS splib07 is not reachable without a browser challenge | ADR-001 |
| A6 | Absolute registration accuracy | **Indicative ≈ √(7² + hold-out²) m**: EMIT is registered to Sentinel-2, whose absolute geolocation is ≈ 7 m CE95 with the GRI (requirement < 12.5 m) | ESA MPC S2 L1C geometric validation | `report.absolute_accuracy` (M3) |
| B1 | Classes | **4 lithological categories used by the Benguerir literature**: phosphate-rich, carbonate-rich (limestone/dolomite), clay-dominated (marl/clay), siliceous (chert), plus an optional non-lithological « Stériles / verses » class | Minerals 2023 field typology; EGU25 / Minerals 2026 PRISMA mapping (4 classes, OA 0.92) | `LITHOLOGY_PRESETS` |
| B2 | SWIR criterion | Seed-relative band depths at Fe³⁺ 900, Al-OH 2205, Si-OH 2250, CO₃ 2330 nm (+ weak CFA 2150 nm). Francolite is not diagnosed directly. | ADR-001 sources; real data: CO₃ depth 0.104 (carbonate) vs 0.029 (phosphate-compatible) | `validate_absorption` |
| B3 | NDVI threshold | **0.30**, with a **sensitivity report at 0.2 / 0.3 / 0.4** and a warning when the excluded fraction differs by > 10 points | No universal threshold in the literature (site-dependent) → report sensitivity | `excluded.ndvi_fraction_by_threshold` |
| B6 | SAM threshold (new) | **Site-dependent**: measured 3° ≈ 49 % labelled at Khouribga but 80 % at Benguerir. Added a **site-adaptive threshold** (`sam_auto_coverage`): the angle is the quantile of each pixel's nearest-class angle (Benguerir 1.22°, Khouribga 1.41° at 50 %) | Real runs on both basins (`docs/RESULTATS_SITES.md`) | `segmentation_pipeline.py` |
| B4 | Minimum mapping unit | **1 ha** (≈ 3 native EMIT pixels of 0.36 ha) | Polygons smaller than the native 60 m pixel are artefacts of upsampling to 10 m | `min_area_ha` default |
| B5 | Success criterion | **Overall accuracy ≥ 0.85** on spatially independent validation points, reported with the error matrix, user's / producer's accuracies and **95 % Wilson intervals**; reference: OA 0.92 (PRISMA, 4 classes, Benguerir) | Olofsson et al. 2014 good practices; Benguerir PRISMA study | `calibration.py` (`wilson_ci`, `meets_target`) |
| C1 | Extent | Development areas for daily work; full AOI supported (5 min 19 s, reproduces the reference study) | Measured | sites catalogue |
| C2 | Sensors | EMIT (+ Sentinel-2). PRISMA / EnMAP plug in through the same scene contract | Contract `SceneProduct` | `docs/INTERFACE_PFE1.md` |
| C3 | Deployment | Local Docker on a trusted network; no built-in authentication (put behind VPN / SSO proxy) | Ops guide | `docs/EXPLOITATION.md` |
| C4 | Repository | One Git monorepo; PFE 1 owns `/api/data`, PFE 2 `/api/processing` | Spec « Synergie » | repo layout |
| C5 | Seed storage | Browser storage + archived with every job (`job.json`) for reproducibility | Simplicity; each result reproducible | M4 |

## Consequences
- All reports mark these values as provisional. When the supervisor answers, update this ADR and the
  defaults; the calibration script then replaces the literature-based thresholds with measured ones.
