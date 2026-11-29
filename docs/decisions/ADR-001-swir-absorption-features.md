# ADR-001 — Absorption features for "validation des creux d'absorption SWIR" (M4)

- **Status:** proposed (default implemented, to confirm with supervisor) · 2026-11-29
- **Code:** `backend/geocore/m4_segmentation/spectral_features.py` (+ display mirror `frontend/src/features/processing/absorptionFeatures.ts`)

## Context
The spec asks M4 to "validate SWIR absorption dips" before keeping propagated phosphate pixels.
The prior guide claimed phosphate absorptions at 2150–2200 and 2300–2350 nm. The literature
check shows this needs correcting:

1. **Carbonate-fluorapatite (francolite) has no strong diagnostic VNIR-SWIR absorption.**
   Fluorapatite is reported as essentially featureless between 2000 and 2500 nm; its diagnostic
   P–O bands are in the mid/thermal infrared (EMIT, PRISMA and EnMAP stop at ~2.5 µm).
2. The **2300–2350 nm** feature that phosphate-rich rocks often show comes from the **carbonate**
   (dolomite ~2320 nm, calcite ~2340 nm) mixed with the phosphate, not from apatite. A Tunisian
   rock-phosphate study separated phosphate from dolomite because phosphate is **flat** between
   2230 and 2400 nm, while dolomite has a strong absorption there.
3. Benguerir mine-waste spectroscopy (Morocco, 2025) found mixtures of dominant dolomite,
   illite/smectite/kaolinite, quartz and residual carbonate-fluorapatite. It reports a **weak
   ~2150 nm inflection** consistent with carbonate-fluorapatite, used only as supporting evidence.
4. At EMIT's 60 m, a sensor intercomparison found that only the strong calcite absorption stays
   clearly visible. So weak features will often fall below noise in our data.

## Decision
Use the well-established absorption features **of the minerals that phosphate is mixed with
or must be told apart from** (positions from the classic Hunt / Clark / USGS spectral-library
literature), plus the weak CFA indicator flagged as low confidence:

| Key | Centre (nm) | Continuum shoulders (nm) | Minerals | Confidence | Role in the phosphate rule |
|---|---|---|---|---|---|
| `fe3_900` | 900 | 760 – 1270 | hematite, goethite | high | Context (ferruginous covers / soils) |
| `cfa_2150` | 2150 | 2110 – 2180 | carbonate-fluorapatite | **low** | Supporting evidence only; overlaps the kaolinite 2165 nm doublet |
| `aloh_2205` | 2205 | 2120 – 2250 | kaolinite, smectite, illite | high | Reject clay-dominated pixels (marls) |
| `sioh_2250` | 2250 | 2180 – 2290 | opal / chert | medium | Context (chert beds in the series) |
| `co3_2330` | 2330 (min. searched ±20 nm) | 2250 – 2400 | dolomite ~2320, calcite ~2340 | high | Phosphate = **weak** CO₃ dip compared with carbonate beds |

The atmospheric water bands at 1340–1450 and 1790–1960 nm are excluded (EMIT bad bands).

**Band depth** = 1 − R(λ_min) / R_continuum, with a straight-line continuum between the shoulders.

**Validation rule (two layers):**
1. **Seed-relative (main rule, works for any class):** for each class, compute the band-depth
   vector of its seeds. Keep a candidate pixel only if every enabled band depth is within
   `median_seed ± k·MAD` (default k = 3, MAD floor 0.005). This checks that the pixel has
   *the same* absorption dips as the geologist's seeds, without hard-coding mineralogy.
2. **Phosphate preset (expert rule, optional):** `BD_co3_2330 < t_co3` (default 0.08) AND
   `BD_aloh_2205 < t_aloh` (default 0.05); `BD_cfa_2150 > 0` adds a confidence bonus but is
   never required. **Thresholds are placeholders**, to calibrate on seeds in known phosphate
   layers vs. known dolomite/marl layers of Ouled Abdoun.

Plus the separate NDVI exclusion (Sentinel-2 B08/B04 from the fused cube, default NDVI > 0.30 → excluded).

Sentinel-2 B11/B12 are too broad to resolve these features. They are used only for NDVI and
for display, never for the absorption-dip rule.

## Consequences
- The UI and the report must say "phosphate-compatible", not "phosphate detected".
- Every threshold and window is an API parameter; the defaults are saved in each job's `params.json`.
- To confirm with the supervisor: thresholds, whether to enable the CFA 2150 nm indicator, and
  lab/XRD ground truth for calibration.

## Sources
- Effect of grain size and mineral mixing on carbonate absorption features in the SWIR and TIR (Zaini et al., *Remote Sensing* 2012) — https://doi.org/10.3390/rs4040987
- Optical Remote Sensing for Fluorapatite Content Estimation (IntechOpen chapter) — https://www.intechopen.com/chapters/84857
- Integrating VNIR–SWIR spectroscopy and handheld XRF … phosphate mine waste rocks in Benguerir, Morocco (*Sensors* 2025) — https://pmc.ncbi.nlm.nih.gov/articles/PMC12787406 · https://www.mdpi.com/1424-8220/26/1/2
- Spatially constrained machine learning for PRISMA-based lithological mapping of phosphate mine waste rocks (*Minerals* 2026) — https://doi.org/10.3390/min16060619
- A spectral and spatial comparison of satellite-based hyperspectral data for geological mapping (PRISMA / EnMAP / EMIT) — https://www.researchgate.net/publication/381310135
- Spectra of phosphate minerals as obtained by VNIR reflectance, TIR emission and Mössbauer analyses — https://www.researchgate.net/publication/253518500
- Classic band-position references to cite in the report: Hunt (1977, *Geophysics*); Clark et al. (1990, *JGR*); USGS Spectral Library v7 (Kokaly et al., 2017).
