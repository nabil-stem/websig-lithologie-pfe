"""C3 validation of the M5 unmixing chain on public data with known answers.

* DC1 (simulated, 5 USGS minerals) and Samson (real, 3 materials): endmember angle (SAD) and
  abundance RMSE of HySime → VCA → FCLS, against the reference endmembers / abundances.
* FCLS exactness: the app's batched active-set solver against scipy's per-pixel NNLS.
* Mineral identification: every library mineral, convolved to EMIT bands with 0.5 % noise,
  must be recognised at the mineral level; and Cuprite's endmembers are read (alunite, white
  micas, smectite are the expected SWIR minerals of the district).

Writes lab/unmixing/results/*.csv and prints a summary. Usage (from lab/):
    PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe unmixing/validate.py
"""

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import nnls

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import datasets as d  # noqa: E402

from geocore.m5_unmixing import (  # noqa: E402
    convolve, fcls, hysime, identify, load_builtin, match_endmembers, sad_deg, vca)
from geocore.m5_unmixing.library import absorption_feature  # noqa: E402

OUT = Path(__file__).resolve().parent / "results"
OUT.mkdir(exist_ok=True)
SEEDS = range(5)


def reference_fcls(e, y, delta=1e3):
    aug = np.vstack([delta * np.ones((1, e.shape[1])), e])
    out = np.array([nnls(aug, np.concatenate([[delta], c]), maxiter=5000)[0] for c in y.T]).T
    return out / out.sum(axis=0)


def unmixing_benchmark() -> pd.DataFrame:
    rows = []
    for name, loader in (("DC1", d.dc1), ("Samson", d.samson)):
        scene, e_ref, a_ref = loader()
        y = scene.cube.reshape(-1, scene.cube.shape[-1]).T
        a_ref = a_ref.reshape(-1, a_ref.shape[-1]).T
        p = e_ref.shape[1]
        k = hysime(y).n_endmembers
        for seed in SEEDS:
            t = time.time()
            e, _ = vca(y, p, seed=seed)
            e = e[:, match_endmembers(e, e_ref)]
            a = fcls(e, y)
            rows.append({"dataset": name, "seed": seed, "p_true": p, "hysime": k,
                         "sad_mean_deg": sad_deg(e, e_ref).mean(),
                         "sad_max_deg": sad_deg(e, e_ref).max(),
                         "abundance_rmse": float(np.sqrt(np.mean((a - a_ref) ** 2))),
                         "oracle_rmse": float(np.sqrt(np.mean((fcls(e_ref, y) - a_ref) ** 2))),
                         "seconds": time.time() - t})
    return pd.DataFrame(rows)


def fcls_exactness() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    rows = []
    for p in (4, 8, 12):
        e = rng.random((120, p))
        y = e @ rng.dirichlet(np.full(p, 0.3), 100_000).T \
            + 0.02 * rng.standard_normal((120, 100_000)) + 0.05 * rng.random((1, 100_000))
        t = time.time()
        a = fcls(e, y)
        seconds = time.time() - t
        ref = reference_fcls(e, y[:, :300])
        objective = lambda ab: np.sum((e @ ab - y[:, :300]) ** 2, axis=0)  # noqa: E731
        rows.append({"p": p, "pixels": y.shape[1], "seconds": seconds,
                     "max_abs_diff_vs_scipy": float(np.abs(a[:, :300] - ref).max()),
                     "worst_objective_ratio": float(np.max(objective(a[:, :300]) / objective(ref))),
                     "outside_simplex": float(np.mean((np.linalg.lstsq(e, y[:, :2000], rcond=None)[0]
                                                       < 0).any(axis=0)))})
    return pd.DataFrame(rows)


def identification() -> tuple[pd.DataFrame, pd.DataFrame]:
    library = load_builtin()
    wl = np.linspace(381.0, 2493.0, 285)
    good = ~(((wl > 1320) & (wl < 1440)) | ((wl > 1796) & (wl < 1967)))
    wl = wl[good]
    refs = convolve(library, wl, np.full(wl.size, 8.5))
    rng = np.random.default_rng(1)
    rows = []
    origins = library.origins or ["?"] * len(library)
    for i, name in enumerate(library.names):
        if np.isfinite(refs[i]).mean() < 0.9:      # spectra covering < 90 % of EMIT's bands
            continue
        result = identify(refs[i] * (1 + 0.005 * rng.standard_normal(wl.size)), wl, library,
                          convolved=refs)
        rows.append({"spectrum": name, "origin": origins[i],
                     "mineral": name.split(" ")[0].split("_")[0],
                     "found": result.matches[0].mineral, "diagnostic": result.diagnostic,
                     "swir_depth": result.swir_depth})
    self_id = pd.DataFrame(rows)
    self_id["correct"] = self_id["mineral"] == self_id["found"]

    scene, _ = d.cuprite()
    y = scene.cube.reshape(-1, scene.cube.shape[-1]).T
    e, _ = vca(y, 12, seed=0)
    cuprite = []
    for k in range(e.shape[1]):
        result = identify(e[:, k], scene.wavelengths_nm, library)
        feature = absorption_feature(e[:, k], scene.wavelengths_nm)
        cuprite.append({"endmember": k + 1, "diagnostic": result.diagnostic,
                        "swir_depth": result.swir_depth,
                        "absorption_nm": feature["position_nm"] if feature else None,
                        "family": feature["family"] if feature and result.diagnostic else "—",
                        "candidates": ", ".join(m.mineral for m in result.matches)})
    return self_id, pd.DataFrame(cuprite)


if __name__ == "__main__":
    bench = unmixing_benchmark()
    bench.to_csv(OUT / "unmixing_benchmark.csv", index=False)
    print(bench.groupby("dataset")[["hysime", "sad_mean_deg", "abundance_rmse", "oracle_rmse",
                                    "seconds"]].agg(["mean", "std"]).round(4).to_string())
    exact = fcls_exactness()
    exact.to_csv(OUT / "fcls_exactness.csv", index=False)
    print(exact.round(7).to_string(index=False))
    self_id, cuprite = identification()
    self_id.to_csv(OUT / "library_self_identification.csv", index=False)
    cuprite.to_csv(OUT / "cuprite_endmembers.csv", index=False)
    print(self_id.groupby("origin")["correct"].agg(["mean", "size"]).round(3).to_string())
    print(f"self-identification: {self_id['correct'].mean():.1%} of {len(self_id)} spectra "
          f"({self_id.groupby('mineral')['correct'].mean().mean():.1%} averaged per mineral)")
    print(self_id.loc[~self_id["correct"], ["spectrum", "found", "diagnostic"]].to_string(index=False))
    print(cuprite.to_string(index=False))
