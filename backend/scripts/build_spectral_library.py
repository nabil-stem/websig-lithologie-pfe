"""Build geocore's compact mineral library from USGS splib07a ASD spectra (public domain, CC0).

Input: a folder with ``index.json``, ``wavelengths_asd_nm.txt`` and ``minerals/*.txt`` (USGS ASCII
"AREF" files: one title line, then one reflectance per ASD channel, -1.23e34 = deleted channel),
e.g. the splib07a subset mirrored by github.com/rashwin88/hsi-anomaly-foundations-allotrope.
Output: ``geocore/m5_unmixing/data/usgs_splib07a_minerals.npz`` on a 2 nm grid (ASD spectra
have 3–10 nm resolution, so 2 nm loses nothing before convolution to EMIT's ≈ 8.5 nm bands).

Usage: python backend/scripts/build_spectral_library.py lab/data/splib07a
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

OUT = (Path(__file__).resolve().parents[1] / "geocore" / "m5_unmixing" / "data"
       / "usgs_splib07a_minerals.npz")
STEP_NM = 2


def main(source: Path) -> None:
    index = json.loads((source / "index.json").read_text("utf-8"))
    wl = np.loadtxt(source / "wavelengths_asd_nm.txt", comments="#")
    keep = np.arange(0, len(wl), STEP_NM)
    names, samples, records, spectra = [], [], [], []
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
        samples.append(entry["sample"])
        records.append(int(entry["record"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        OUT, wavelengths_nm=np.round(wl[keep], 2).astype(np.float32),
        reflectance=np.stack(spectra), names=np.array(names), samples=np.array(samples),
        records=np.array(records), source=np.array(
            "USGS Spectral Library Version 7 (splib07a, ASD), Kokaly et al. 2017, "
            "doi:10.5066/F7RR1WDJ — public domain"))
    size_mb = OUT.stat().st_size / 1e6
    print(f"{len(names)} spectra × {len(keep)} channels → {OUT} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
