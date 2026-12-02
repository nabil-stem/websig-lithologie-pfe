"""Unmix a whole cube COG (fused 10 m cube or HSI-direct 60 m cube) into abundance maps.

1. Pick the HSI bands of the cube within the spectral range (edges below 420 nm and above 2450 nm
   are noisy and excluded; ``swir`` keeps 2000–2450 nm, where clays and carbonates absorb).
2. Sample up to ``sample_pixels`` valid pixels spread over the whole image (read through the COG
   overviews), estimate the number of materials with HySime (capped: HySime over-estimates on
   real scenes) and extract the endmembers with VCA.
3. Fully constrained abundances for every pixel, streamed by blocks of rows at the processing
   resolution (the native one, or a COG overview when the image exceeds ``max_pixels``), with the
   per-pixel reconstruction RMSE.
4. Each endmember is compared with the mineral library (candidates, not identifications).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.windows import Window

from .algorithms import fcls, hysime, vca
from .library import (
    CONTEXTS,
    SpectralLibrary,
    absorption_feature,
    convolve,
    identify,
    load_builtin,
    restrict,
)

Progress = Callable[[float, str, str], None]
RANGES_NM = {"full": (420.0, 2450.0), "swir": (2000.0, 2450.0)}
ABUNDANCE_NAME = "abundances.tif"
RMSE_NAME = "rmse.tif"
ENDMEMBERS_NAME = "endmembers.json"


@dataclass
class UnmixingOutput:
    report: dict
    abundances_path: Path
    rmse_path: Path
    endmembers_path: Path


def _hsi_bands(meta: dict, spectral_range: str) -> list[dict]:
    low, high = RANGES_NM[spectral_range]
    bands = [b for b in meta["bands"] if b["source"] == "HSI" and low <= b["wavelength_nm"] <= high]
    if len(bands) < 5:
        raise ValueError(f"Pas assez de bandes hyperspectrales dans {low:.0f}–{high:.0f} nm")
    return bands


def _read(src, indexes: list[int], window: Window | None, scale: float,
          nodata: float) -> np.ndarray:
    data = src.read(indexes, window=window, masked=False).astype("float32")
    invalid = data == nodata
    data *= scale
    data[invalid] = np.nan
    return data


def _level(cog: Path, max_pixels: int) -> tuple[int, int | None]:
    """Smallest COG pyramid factor whose image fits ``max_pixels`` → (factor, overview_level).

    Reading a stored overview is ~50× faster than resampling the full-resolution tiles on the fly
    (measured: 1.2 s vs 57 s on the 2461 × 1898 × 135 Youssoufia cube).
    """
    with rasterio.open(cog) as src:
        pixels, factors = src.height * src.width, src.overviews(1)
    if pixels <= max_pixels or not factors:
        return 1, None
    for level, factor in enumerate(factors):
        if pixels / factor ** 2 <= max_pixels:
            return factor, level
    return factors[-1], len(factors) - 1


def unmix_cube(cog: Path, meta: dict, out_dir: Path, *, n_endmembers: int | None = None,
               max_endmembers: int = 8, spectral_range: str = "full",
               sample_pixels: int = 40_000, max_pixels: int = 6_000_000, seed: int = 0,
               library: SpectralLibrary | None = None, mineral_context: str = "all",
               progress: Progress = lambda *_: None
               ) -> UnmixingOutput:
    if spectral_range not in RANGES_NM:
        raise ValueError("spectral_range must be 'full' or 'swir'")
    if mineral_context not in CONTEXTS:
        raise ValueError(f"mineral_context must be one of {sorted(CONTEXTS)}")
    bands = _hsi_bands(meta, spectral_range)
    indexes = [b["index"] for b in bands]
    wl = np.array([b["wavelength_nm"] for b in bands], float)
    fwhm = np.array([b["fwhm_nm"] if b["fwhm_nm"] is not None else np.nan for b in bands])
    scale = 1.0 / float(meta.get("scale", 10_000))
    nodata = float(meta.get("nodata", -9999))
    rng = np.random.default_rng(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Sample for HySime / VCA from a stored overview of at most ~1 M pixels.
    progress(0.03, "échantillon", "Échantillon de pixels répartis sur toute l'image")
    _, sample_level = _level(cog, 1_000_000)
    with rasterio.open(cog, overview_level=sample_level) as src:
        overview = _read(src, indexes, None, scale, nodata)
    flat = overview.reshape(len(indexes), -1)
    valid = np.flatnonzero(np.isfinite(flat).all(axis=0))
    if valid.size < 50:
        raise ValueError("Trop peu de pixels valides pour le démélange")
    pick = rng.choice(valid, size=min(sample_pixels, valid.size), replace=False)
    sample = flat[:, pick].astype(np.float64)
    del overview, flat

    progress(0.10, "hysime", "Nombre de matériaux (HySime)")
    estimate = hysime(sample).n_endmembers
    p = int(n_endmembers) if n_endmembers else int(min(max(estimate, 2), max_endmembers))
    progress(0.15, "vca", f"Extraction de {p} spectres purs (VCA)")
    endmembers, _ = vca(sample, p, seed=seed)
    endmembers = np.clip(endmembers, 0.0, None)

    # 2. Abundances by blocks of rows, at full resolution or on a stored overview.
    factor, level = _level(cog, max_pixels)
    with rasterio.open(cog, overview_level=level) as src:
        rows, cols, transform, crs = src.height, src.width, src.transform, src.crs
        abundances = np.full((p, rows, cols), np.nan, dtype="float32")
        rmse = np.full((rows, cols), np.nan, dtype="float32")
        step = max(1, 40_000_000 // (cols * len(indexes)))   # ≈ 160 MB of float32 per block
        for r0 in range(0, rows, step):
            r1 = min(rows, r0 + step)
            block = _read(src, indexes, Window(0, r0, cols, r1 - r0), scale, nodata)
            y = block.reshape(len(indexes), -1)
            ok = np.isfinite(y).all(axis=0)
            if ok.any():
                a = fcls(endmembers, y[:, ok].astype(np.float64))
                residual = endmembers @ a - y[:, ok]
                out = np.full((p, y.shape[1]), np.nan, dtype="float32")
                out[:, ok] = a
                abundances[:, r0:r1] = out.reshape(p, r1 - r0, cols)
                err = np.full(y.shape[1], np.nan, dtype="float32")
                err[ok] = np.sqrt(np.mean(residual ** 2, axis=0))
                rmse[r0:r1] = err.reshape(r1 - r0, cols)
            progress(0.20 + 0.65 * r1 / rows, "fcls", f"Abondances : lignes {r1}/{rows}")

    # 3. Order by mean abundance, identify, write.
    mean_abundance = np.nanmean(abundances.reshape(p, -1), axis=1)
    order = np.argsort(-mean_abundance)
    endmembers, abundances, mean_abundance = endmembers[:, order], abundances[order], \
        mean_abundance[order]
    progress(0.88, "identification", "Comparaison à la bibliothèque USGS")
    library = restrict(library or load_builtin(), CONTEXTS[mineral_context])
    refs = convolve(library, wl, fwhm if np.isfinite(fwhm).all() else None)
    members = []
    for k in range(p):
        ident = identify(endmembers[:, k], wl, library, convolved=refs)
        feature = absorption_feature(endmembers[:, k], wl)
        best = ident.matches[0] if ident.matches else None
        angle = None if best is None else (best.swir_cr_sam_deg if ident.diagnostic
                                           else best.sam_deg)
        depth = ident.swir_depth or 0.0
        # A small continuum-removed angle on a shallow absorption does not discriminate minerals:
        # confidence requires both a close match and a deep absorption.
        if best is not None and ident.diagnostic and depth >= 0.10 and angle <= 3:
            confidence = "forte"
        elif best is not None and ident.diagnostic and depth >= 0.05 and angle <= 6:
            confidence = "moyenne"
        else:
            confidence = "faible"
        members.append({
            "index": k + 1, "label": f"EM{k + 1}",
            "spectrum": [round(float(v), 5) for v in endmembers[:, k]],
            "mean_abundance": round(float(mean_abundance[k]), 4),
            "swir_depth": ident.swir_depth, "diagnostic": ident.diagnostic,
            "absorption": feature,
            "confidence": confidence,
            "candidates": [{"name": m.name, "mineral": m.mineral, "sam_deg": m.sam_deg,
                            "swir_cr_sam_deg": m.swir_cr_sam_deg} for m in ident.matches],
        })
    for member in members:
        feature = member["absorption"]
        family = (feature["family"] if feature and member["diagnostic"]
                  else "sans absorption SWIR nette")
        best = member["candidates"][0]["mineral"] if member["candidates"] else "?"
        member["title"] = f"{member['label']} — {family} ({best} ?)"

    abundance_path = out_dir / ABUNDANCE_NAME
    profile = {"driver": "GTiff", "width": cols, "height": rows, "crs": crs,
               "transform": transform, "dtype": "float32", "nodata": np.nan, "tiled": True,
               "blockxsize": 256, "blockysize": 256, "compress": "DEFLATE", "predictor": 3}
    with rasterio.open(abundance_path, "w", count=p, **profile) as dst:
        dst.write(abundances)
        for member in members:
            dst.set_band_description(member["index"], member["title"])
        levels = [f for f in (2, 4, 8, 16) if min(rows, cols) // f >= 1]
        if levels:
            dst.build_overviews(levels, Resampling.average)
    rmse_path = out_dir / RMSE_NAME
    with rasterio.open(rmse_path, "w", count=1, **profile) as dst:
        dst.write(rmse, 1)
        dst.set_band_description(1, "RMSE de reconstruction (réflectance)")
    finite_rmse = rmse[np.isfinite(rmse)]
    report = {
        "spectral_range": spectral_range, "range_nm": list(RANGES_NM[spectral_range]),
        "bands_used": len(indexes), "wavelengths_nm": [round(float(v), 2) for v in wl],
        "processing": {"width": cols, "height": rows, "overview_factor": factor,
                       "resolution_m": round(abs(transform.a), 2), "crs": str(crs)},
        "sample_pixels": int(sample.shape[1]), "hysime_estimate": int(estimate),
        "n_endmembers": p, "n_endmembers_source": "utilisateur" if n_endmembers else
        f"HySime ({estimate}) plafonné à {max_endmembers}",
        "endmembers": members,
        "rmse": {"median": round(float(np.median(finite_rmse)), 5) if finite_rmse.size else None,
                 "p95": round(float(np.percentile(finite_rmse, 95)), 5) if finite_rmse.size
                 else None},
        "library": library.source, "library_size": len(library),
        "mineral_context": mineral_context,
        "files": {"abundances": ABUNDANCE_NAME, "rmse": RMSE_NAME, "endmembers": ENDMEMBERS_NAME},
        "limitations": [
            "Les minéraux proposés sont des candidats (angle spectral), pas des identifications : "
            "à confirmer par un géologue et sur le terrain.",
            "Sur des pixels mélangés aux creux peu profonds, la famille d'absorption (argiles, "
            "carbonates…) est fiable ; le nom exact du minéral l'est moins.",
            "La francolite (apatite carbonatée des phosphates) n'est pas dans la bibliothèque "
            "USGS : ajoutez des spectres d'échantillons via WEBSIG_SPECTRAL_LIBRARY_DIR.",
            "HySime surestime souvent le nombre de matériaux sur une scène réelle : "
            "il est plafonné.",
        ],
    }
    endmembers_path = out_dir / ENDMEMBERS_NAME
    endmembers_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    progress(1.0, "terminé", f"{p} matériaux, abondances {cols} × {rows}")
    return UnmixingOutput(report, abundance_path, rmse_path, endmembers_path)
