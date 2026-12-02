"""Build geocore's compact mineral library from USGS spectral libraries (public domain).

1. USGS splib07a, minerals chapter, ASD spectra (Kokaly et al. 2017): a folder with
   ``index.json``, ``wavelengths_asd_nm.txt`` and ``minerals/*.txt`` (USGS ASCII "AREF" files:
   one title line, then one reflectance per ASD channel, -1.23e34 = deleted channel), e.g. the
   subset mirrored by github.com/rashwin88/hsi-anomaly-foundations-allotrope (307 spectra).
2. Optionally, USGS splib06a convolved to AVIRIS 2018 (Clark et al. 2007; SPECPR binary
   ``s06av18a`` + ``s06av18a.list`` from github.com/PSI-edu/spectroscopy-tetracorder,
   sl1/usgs/library06.conv): only the minerals whose species is absent from (1) are added —
   montmorillonite, illite, gypsum, palygorskite, apatites, buddingtonite… — one spectrum per
   sample. AVIRIS channels (≈ 10 nm wide) are interpolated onto the common grid; they are
   convolved once more to the sensor's bands at use, which widens features slightly.

Output: ``geocore/m5_unmixing/data/usgs_splib07a_minerals.npz`` on a 2 nm grid.

Usage: python backend/scripts/build_spectral_library.py lab/data/splib07a [lab/data/splib06]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from specpr import list_records, read_record  # noqa: E402

OUT = (Path(__file__).resolve().parents[1] / "geocore" / "m5_unmixing" / "data"
       / "usgs_splib07a_minerals.npz")
STEP_NM = 2
SPLIB06_MINERALS_END = 5316        # first record after the minerals chapter of s06av18a


def species(name: str) -> str:
    return name.split(" ")[0].split("_")[0]


def splib07a(source: Path):
    index = json.loads((source / "index.json").read_text("utf-8"))
    wl = np.loadtxt(source / "wavelengths_asd_nm.txt", comments="#")
    keep = np.arange(0, len(wl), STEP_NM)
    names, spectra = [], []
    for entry in index["entries"]:
        if entry["chapter"] != "minerals":
            continue
        path = source / entry["path"].replace("spectra/", "")
        values = np.loadtxt(path, skiprows=1)
        if values.shape != wl.shape:
            raise ValueError(f"{path.name}: {values.shape} values for {wl.shape} wavelengths")
        values[values < -1e30] = np.nan
        spectra.append(values[keep].astype(np.float32))
        names.append(entry["name"])
    return np.round(wl[keep], 2), names, spectra


def splib06_missing(source: Path, grid: np.ndarray, known: set[str]):
    library = source / "s06av18a"
    wl = read_record(library, 6).data * 1000.0
    order = np.argsort(wl)
    names, spectra, seen = [], [], set()
    for number, title in list_records(source / "s06av18a.list", 224):
        if number >= SPLIB06_MINERALS_END or "s06av18a" not in title:
            continue
        name = title.split(" s06av18a")[0].strip()
        if name in seen or species(name) in known:
            continue
        record = read_record(library, number)
        values = record.data[order]
        ok = np.isfinite(values)
        if ok.sum() < 150:
            continue
        seen.add(name)
        spectra.append(np.interp(grid, wl[order][ok], values[ok], left=np.nan, right=np.nan)
                       .astype(np.float32))
        names.append(name)
    return names, spectra


def main(splib07_dir: Path, splib06_dir: Path | None) -> None:
    grid, names, spectra = splib07a(splib07_dir)
    origins = ["splib07a ASD"] * len(names)
    if splib06_dir is not None:
        extra_names, extra = splib06_missing(splib06_dir, grid, {species(n) for n in names})
        names += extra_names
        spectra += extra
        origins += ["splib06a AVIRIS 2018"] * len(extra_names)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        OUT, wavelengths_nm=grid.astype(np.float32), reflectance=np.stack(spectra),
        names=np.array(names), origins=np.array(origins), source=np.array(
            "USGS Spectral Library Version 7 (splib07a, Kokaly et al. 2017, doi:10.5066/F7RR1WDJ)"
            " + splib06a convolved to AVIRIS (Clark et al. 2007, USGS DDS 231) — public domain"))
    size_mb = OUT.stat().st_size / 1e6
    print(f"{len(names)} spectra ({origins.count('splib06a AVIRIS 2018')} from splib06a) "
          f"× {len(grid)} channels → {OUT} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else None)
