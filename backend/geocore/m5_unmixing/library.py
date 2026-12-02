"""Mineral spectral library: load, convolve to a sensor's bands, and rank candidate minerals.

The built-in library (577 mineral spectra, public domain; ``scripts/build_spectral_library.py``)
is the USGS splib07a mineral chapter (ASD, 307 spectra) completed with the 137 species it lacks
from splib06a convolved to AVIRIS (montmorillonite, illite, gypsum, palygorskite, apatites…).
Extra reference spectra can be added from a folder of two-column text files (wavelength in nm or
µm, reflectance), e.g. field or laboratory spectra of the client's own samples (francolite).

Identification is a *hypothesis*: an endmember is compared with every library spectrum by the
spectral angle (SAM) over the whole range and by the angle between continuum-removed spectra in
the SWIR (2000–2450 nm), where clays, carbonates and sulphates have their diagnostic absorptions.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

BUILTIN = Path(__file__).resolve().parent / "data" / "usgs_splib07a_minerals.npz"
SWIR_WINDOW_NM = (2000.0, 2450.0)


@dataclass
class SpectralLibrary:
    names: list[str]
    wavelengths_nm: np.ndarray   # (channels,)
    reflectance: np.ndarray      # (n, channels), NaN = no data
    source: str
    origins: list[str] | None = None   # per spectrum: "splib07a ASD", "splib06a AVIRIS 2018"…

    def __len__(self) -> int:
        return len(self.names)


# Minerals plausible in sedimentary phosphate basins (carbonates, evaporites, clays, silica,
# apatites, iron oxides, sulphates). Restricting the candidates to a geological context is what
# expert systems such as USGS Tetracorder do: at 60 m, with mixed pixels and shallow absorptions,
# many minerals share an absorption position and the full library proposes implausible ones.
SEDIMENTARY_MINERALS = frozenset({
    "Calcite", "Dolomite", "Aragonite", "Siderite", "Gypsum", "Anhydrite", "Bassanite", "Halite",
    "Kaolinite", "Dickite", "Halloysite", "Nacrite", "Montmorillonite", "Illite", "Beidellite",
    "Nontronite", "Saponite", "Palygorskite", "Sepiolite", "Rectorite", "Corrensite",
    "Glauconite", "Clinochlore", "Chlorite", "Muscovite", "Quartz", "Chert", "Chalcedony", "Opal",
    "Fluorapatite", "Hydroxyl-Apatite", "Chlorapatite", "Goethite", "Hematite", "Limonite",
    "Ferrihydrite", "Jarosite", "Celestite", "Barite", "Strontianite",
})
CONTEXTS = {"all": None, "sedimentary": SEDIMENTARY_MINERALS}


def restrict(library: SpectralLibrary, minerals: frozenset[str] | None) -> SpectralLibrary:
    """Only the spectra whose species is in ``minerals`` (None keeps everything)."""
    if minerals is None:
        return library
    keep = [i for i, name in enumerate(library.names) if mineral_of(name) in minerals]
    origins = None if library.origins is None else [library.origins[i] for i in keep]
    return SpectralLibrary([library.names[i] for i in keep], library.wavelengths_nm,
                           library.reflectance[keep], library.source, origins)


def load_builtin() -> SpectralLibrary:
    with np.load(BUILTIN) as data:
        names = [str(n) for n in data["names"]]
        origins = ([str(o) for o in data["origins"]] if "origins" in data.files
                   else ["splib07a ASD"] * len(names))
        return SpectralLibrary(names, data["wavelengths_nm"].astype(np.float64),
                               data["reflectance"].astype(np.float64), str(data["source"]),
                               origins)


def load_folder(folder: Path, grid_nm: np.ndarray) -> SpectralLibrary:
    """Two-column text files (``#`` comments allowed); the file stem is the spectrum name."""
    names, rows = [], []
    for path in sorted(Path(folder).glob("*.txt")) + sorted(Path(folder).glob("*.csv")):
        values = np.loadtxt(path, comments="#", delimiter="," if path.suffix == ".csv" else None)
        if values.ndim != 2 or values.shape[1] != 2:
            raise ValueError(f"{path.name}: two columns expected (wavelength, reflectance)")
        wl, refl = values[:, 0], values[:, 1]
        if wl.max() < 50:                      # micrometres
            wl = wl * 1000.0
        refl = np.where(refl < -1e30, np.nan, refl)
        order = np.argsort(wl)
        ok = np.isfinite(refl[order])
        rows.append(np.interp(grid_nm, wl[order][ok], refl[order][ok], left=np.nan, right=np.nan))
        names.append(path.stem)
    table = np.array(rows).reshape(-1, len(grid_nm))
    return SpectralLibrary(names, np.asarray(grid_nm, float), table, f"dossier {folder}",
                           [f"dossier {Path(folder).name}"] * len(names))


def merge(*libraries: SpectralLibrary) -> SpectralLibrary:
    grid = libraries[0].wavelengths_nm
    rows, names, origins = [], [], []
    for lib in libraries:
        if lib.wavelengths_nm.shape != grid.shape or not np.allclose(lib.wavelengths_nm, grid):
            raise ValueError("libraries must share one wavelength grid")
        rows.append(lib.reflectance)
        names += lib.names
        origins += lib.origins or [lib.source] * len(lib.names)
    source = " + ".join(lib.source for lib in libraries)
    return SpectralLibrary(names, grid, np.vstack(rows), source, origins)


def convolve(library: SpectralLibrary, centres_nm: np.ndarray,
             fwhm_nm: np.ndarray | None = None) -> np.ndarray:
    """Library resampled to sensor bands with Gaussian responses → (n, bands), NaN if uncovered.

    A band is NaN for a spectrum when less than 80 % of its response falls on valid samples.
    """
    centres = np.asarray(centres_nm, float)
    if fwhm_nm is None or not np.isfinite(np.asarray(fwhm_nm, float)).all():
        spacing = np.gradient(centres) if len(centres) > 1 else np.array([10.0])
        fwhm = np.abs(spacing)
    else:
        fwhm = np.asarray(fwhm_nm, float)
    sigma = np.maximum(fwhm, 1e-3) / (2 * np.sqrt(2 * np.log(2)))
    grid = library.wavelengths_nm
    weights = np.exp(-0.5 * ((grid[None, :] - centres[:, None]) / sigma[:, None]) ** 2)
    weights /= weights.sum(axis=1, keepdims=True)                 # (bands, channels)
    valid = np.isfinite(library.reflectance)
    values = np.where(valid, library.reflectance, 0.0)
    out = values @ weights.T
    coverage = valid.astype(float) @ weights.T
    with np.errstate(invalid="ignore", divide="ignore"):
        out = out / coverage
    out[coverage < 0.8] = np.nan
    return out


def continuum_removed(spectra: np.ndarray, wavelengths_nm: np.ndarray) -> np.ndarray:
    """Divide each spectrum (n, bands) by its upper convex hull (NaN-free rows expected)."""
    wl = np.asarray(wavelengths_nm, float)
    out = np.full_like(spectra, np.nan, dtype=float)
    for i, s in enumerate(np.asarray(spectra, float)):
        hull = [0]
        for j in range(1, len(wl)):
            while len(hull) >= 2:
                a, b = hull[-2], hull[-1]
                # Remove b if it lies below the segment a → j (keep the upper hull).
                if (s[b] - s[a]) * (wl[j] - wl[a]) <= (s[j] - s[a]) * (wl[b] - wl[a]):
                    hull.pop()
                else:
                    break
            hull.append(j)
        continuum = np.interp(wl, wl[hull], s[hull])
        out[i] = s / np.maximum(continuum, 1e-9)
    return out


def _angles(x: np.ndarray, refs: np.ndarray) -> np.ndarray:
    """Angle (°) between spectrum x (bands,) and each row of refs (n, bands), NaN-aware."""
    ok = np.isfinite(refs) & np.isfinite(x)[None, :]
    xa = np.where(ok, x[None, :], 0.0)
    ra = np.where(ok, refs, 0.0)
    cos = (xa * ra).sum(1) / np.maximum(np.linalg.norm(xa, axis=1) * np.linalg.norm(ra, axis=1),
                                        1e-12)
    angles = np.degrees(np.arccos(np.clip(cos, -1, 1)))
    angles[ok.sum(1) < max(5, 0.5 * len(x))] = np.nan
    return angles


# Below this continuum-removed depth (after a 5-band moving average, which keeps 0.5 % noise from
# faking dips), a spectrum has no diagnostic SWIR absorption: quartz 1.3 %, hematite 1.7 %,
# dolomite 4.9 %, goethite 5.2 %, calcite 18 %, kaolinite 37 % (EMIT-like bands, 0.5 % noise).
MIN_SWIR_DEPTH = 0.04


def swir_depth(spectrum: np.ndarray, wavelengths_nm: np.ndarray) -> float:
    """Deepest continuum-removed absorption of a lightly smoothed spectrum (edges excluded)."""
    x = np.asarray(spectrum, float)
    smooth = np.convolve(x, np.ones(5) / 5, mode="same")
    smooth[:2], smooth[-2:] = x[:2], x[-2:]
    removed = continuum_removed(smooth[None, :], np.asarray(wavelengths_nm, float))[0]
    return float(1.0 - np.nanmin(removed[2:-2]))


# Position of the deepest SWIR absorption → mineral family (Clark et al. 1990; Hunt 1977). This
# is what a geologist reads first; library names are only candidates within the family.
ABSORPTION_FAMILIES = (
    (2150.0, 2235.0, "Al-OH", "argiles et micas (kaolinite, smectite, illite, muscovite)"),
    (2235.0, 2285.0, "Fe-OH / Si-OH", "chlorite ferrifère, jarosite, silice hydratée (opale)"),
    (2285.0, 2365.0, "CO₃ / Mg-OH",
     "carbonates (dolomite ≈ 2320, calcite ≈ 2340 nm), talc, chlorite"),
)


def absorption_feature(spectrum: np.ndarray, wavelengths_nm: np.ndarray,
                       window: tuple[float, float] = (2100.0, 2400.0)) -> dict | None:
    """Deepest continuum-removed absorption in ``window``: position, depth and mineral family."""
    wl = np.asarray(wavelengths_nm, float)
    x = np.asarray(spectrum, float)
    inside = (wl >= window[0] - 60) & (wl <= window[1] + 60) & np.isfinite(x)
    if inside.sum() < 8:
        return None
    w, s = wl[inside], x[inside]
    smooth = np.convolve(s, np.ones(3) / 3, mode="same")
    smooth[0], smooth[-1] = s[0], s[-1]
    removed = continuum_removed(smooth[None, :], w)[0]
    core = (w >= window[0]) & (w <= window[1])
    i = int(np.flatnonzero(core)[np.argmin(removed[core])])
    position, depth = float(w[i]), float(1.0 - removed[i])
    family = next(((code, text) for low, high, code, text in ABSORPTION_FAMILIES
                   if low <= position < high), ("autre", "hors des familles Al-OH / Fe-OH / CO₃"))
    return {"position_nm": round(position, 1), "depth": round(depth, 4),
            "family": family[0], "family_hint": family[1]}


@dataclass
class Match:
    name: str
    mineral: str             # species (name without sample code), used to keep candidates distinct
    sam_deg: float           # whole spectrum
    swir_cr_sam_deg: float | None   # continuum-removed SWIR window (None if not used)


@dataclass
class Identification:
    matches: list[Match]
    swir_depth: float | None    # deepest continuum-removed absorption in 2000–2450 nm
    diagnostic: bool            # True: ranked on SWIR absorptions; False: on the whole spectrum


def mineral_of(name: str) -> str:
    """'Kaolinite CM9' → 'Kaolinite'; 'Alunite GDS83 Na63' → 'Alunite'."""
    return name.split(" ")[0].split("_")[0]


def identify(spectrum: np.ndarray, wavelengths_nm: np.ndarray, library: SpectralLibrary,
             fwhm_nm: np.ndarray | None = None, top: int = 3,
             convolved: np.ndarray | None = None) -> Identification:
    """Best distinct library minerals for one spectrum.

    With a real SWIR absorption (continuum-removed depth ≥ 3 % in 2000–2450 nm), candidates are
    ranked by the angle between continuum-removed SWIR spectra — the shape of the absorptions.
    A featureless spectrum (shade, varnish, quartz…) would match any featureless reference there,
    so it is ranked by the whole-spectrum angle instead (where iron's ≈ 900 nm band counts) and
    flagged non-diagnostic.
    """
    wl = np.asarray(wavelengths_nm, float)
    x = np.asarray(spectrum, float)
    refs = convolve(library, wl, fwhm_nm) if convolved is None else convolved
    sam = _angles(x, refs)
    swir = (wl >= SWIR_WINDOW_NM[0]) & (wl <= SWIR_WINDOW_NM[1]) & np.isfinite(x)
    cr_sam = np.full(len(library), np.nan)
    depth = None
    if swir.sum() >= 10:
        cr_x = continuum_removed(x[swir][None, :], wl[swir])[0]
        depth = swir_depth(x[swir], wl[swir])
        complete = np.isfinite(refs[:, swir]).all(axis=1)
        if depth >= MIN_SWIR_DEPTH and complete.any():
            cr_refs = continuum_removed(refs[complete][:, swir], wl[swir])
            cr_sam[complete] = _angles(cr_x, cr_refs)
    diagnostic = bool(np.isfinite(cr_sam).any())
    key = cr_sam if diagnostic else sam
    matches: list[Match] = []
    seen: set[str] = set()
    for i in np.argsort(np.where(np.isfinite(key), key, np.inf)):
        if not np.isfinite(key[i]) or len(matches) == top:
            break
        mineral = mineral_of(library.names[i])
        if mineral in seen:
            continue
        seen.add(mineral)
        matches.append(Match(library.names[i], mineral, round(float(sam[i]), 2),
                             round(float(cr_sam[i]), 2) if diagnostic else None))
    return Identification(matches, None if depth is None else round(depth, 4), diagnostic)
