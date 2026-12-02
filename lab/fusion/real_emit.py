"""Real EMIT + Sentinel-2 pair (Khouribga, 19 Aug 2022) for the fusion benchmark.

Two uses, both through ``run_benchmark.py`` (datasets ``khouribga_wald`` and ``khouribga_qnr``):

- **Wald on real sensors** (``khouribga_wald``): the registered EMIT tile at 60 m is the reference;
  it is degraded to 360 m (``protocol.degrade``) and the *real* Sentinel-2 is degraded 10 -> 60 m
  by block mean (the application's 60 m average). Real spectral responses, real residual
  misregistration, 2 h 55 min between the acquisitions — but at 6x coarser scale than the app.
- **Full resolution, no reference** (``khouribga_qnr``): EMIT 60 m + Sentinel-2 10 m on a sub-tile;
  only QNR (D_lambda, D_s) can be computed.

The tile is built exactly like our earlier real-EMIT benchmark: the scenes are read with
``geocore.io.read_scene``, put on a common 60 m grid (``build_common_grids``, band B08), registered
(``register_grids``), EMIT good bands sampled bilinearly at the registered 60 m centres and
Sentinel-2 taken on a 10 m grid sharing the 60 m origin; the first NaN-free 240 x 240 (60 m) tile
is kept. Cached in ``lab/fusion/.cache/khouribga_tile240.npz`` (~140 MB, not versioned).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from fusion.protocol import RATIO, WaldPair, degrade, mtf_sigma

ROOT = Path(__file__).resolve().parents[2]
CACHE = Path(__file__).resolve().parent / ".cache" / "khouribga_tile240.npz"
HSI_ID, MSI_ID = "emit_20220819T140214_khouribga-center", "s2b_20220819T110619_khouribga-center"
TILE = 240              # 60 m pixels (multiple of 6)
QNR_TILE = 48           # 60 m pixels of the full-resolution sub-tile (-> 288 x 288 at 10 m)


def build_tile(path: Path = CACHE, tile: int = TILE) -> Path:
    from pyproj import Transformer
    from rasterio.transform import Affine
    from rasterio.warp import Resampling, reproject
    from scipy.ndimage import map_coordinates

    from geocore.io import read_scene
    from geocore.m3_coregistration import register_grids
    from geocore.m3_coregistration.grid_build import build_common_grids

    data = ROOT / "data"
    manifest = lambda scene: json.loads((data / "interim" / scene / "manifest.json")  # noqa: E731
                                        .read_text("utf-8"))
    msi, hsi = read_scene(manifest(MSI_ID), data), read_scene(manifest(HSI_ID), data)
    co = build_common_grids(msi.data[msi.band_names.index("B08")], msi.transform, msi.crs,
                            hsi.data, hsi.transform, hsi.crs, hsi.wavelengths_nm, hsi.good,
                            band="B08", resolution_m=60.0, hsi_quality=hsi.quality)
    model = register_grids(co.reference, co.moving, resolution_m=60.0).model
    g = co.grid

    good = np.flatnonzero(hsi.good)
    rows, cols = np.mgrid[:g.height, :g.width].astype("float64")
    dy, dx = model.evaluate(rows, cols)
    x = g.x_min + (cols + dx + 0.5) * g.resolution_m
    y = g.y_max - (rows + dy + 0.5) * g.resolution_m
    lon, lat = Transformer.from_crs(g.crs, hsi.crs, always_xy=True).transform(x, y)
    ha = Affine(*hsi.transform)
    coords = np.stack([(lat - ha.f) / ha.e - 0.5, (lon - ha.c) / ha.a - 0.5])
    hs60 = np.stack([map_coordinates(hsi.data[i], coords, order=1, mode="constant", cval=np.nan,
                                     prefilter=False) for i in good], axis=-1).astype("float32")

    ms10 = np.full((g.height * RATIO, g.width * RATIO, msi.data.shape[0]), np.nan, "float32")
    for b in range(msi.data.shape[0]):
        dst = np.full(ms10.shape[:2], np.nan, "float32")
        reproject(msi.data[b], dst, src_transform=Affine(*msi.transform), src_crs=msi.crs,
                  dst_transform=Affine(10.0, 0, g.x_min, 0, -10.0, g.y_max), dst_crs=g.crs,
                  src_nodata=np.nan, dst_nodata=np.nan, resampling=Resampling.nearest)
        ms10[..., b] = dst

    ok = np.isfinite(hs60).all(-1) & np.isfinite(ms10).all(-1).reshape(
        g.height, RATIO, g.width, RATIO).all((1, 3))
    start = next(((r, c) for r in range(0, g.height - tile + 1, RATIO)
                  for c in range(0, g.width - tile + 1, RATIO) if ok[r:r + tile, c:c + tile].all()),
                 None)
    if start is None:
        raise RuntimeError(f"no NaN-free {tile}px tile (valid fraction {ok.mean():.2f})")
    r, c = start
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(path, hs60=hs60[r:r + tile, c:c + tile],
             ms10=ms10[RATIO * r:RATIO * (r + tile), RATIO * c:RATIO * (c + tile)],
             wl=hsi.wavelengths_nm[good], ms_names=np.array(msi.band_names),
             ms_wl=np.asarray(msi.wavelengths_nm), origin=np.array([r, c]),
             model=np.array([model.kind]))
    return path


def _load(path: Path = CACHE):
    if not path.exists():
        build_tile(path)
    return np.load(path)


def wald_pair(blur: str = "box") -> WaldPair:
    """Reduced-resolution pair: reference = EMIT 60 m, inputs = EMIT 360 m + S2 60 m."""
    d = _load()
    reference = d["hs60"].astype(np.float64)
    sigma = None if blur == "box" else mtf_sigma(RATIO)
    msi60 = degrade(d["ms10"].astype(np.float64), RATIO, sigma=None)   # app: 60 m average
    return WaldPair("Khouribga (EMIT réel)", reference, degrade(reference, RATIO, sigma), msi60,
                    d["wl"], [str(n) for n in d["ms_names"]], d["ms_wl"], RATIO, sigma, None,
                    np.zeros((len(d["ms_names"]), len(d["wl"]))))


def full_resolution_pair(size: int = QNR_TILE) -> WaldPair:
    """Full-resolution pair on the central sub-tile; `reference` is None (no truth exists)."""
    d = _load()
    hs60 = d["hs60"]
    r0 = ((hs60.shape[0] - size) // 2 // RATIO) * RATIO
    c0 = ((hs60.shape[1] - size) // 2 // RATIO) * RATIO
    hsi = hs60[r0:r0 + size, c0:c0 + size].astype(np.float64)
    msi = d["ms10"][RATIO * r0:RATIO * (r0 + size), RATIO * c0:RATIO * (c0 + size)]
    return WaldPair("Khouribga (EMIT réel, 10 m)", None, hsi, msi.astype(np.float64), d["wl"],
                    [str(n) for n in d["ms_names"]], d["ms_wl"], RATIO, None, None,
                    np.zeros((len(d["ms_names"]), len(d["wl"]))))


if __name__ == "__main__":
    print(build_tile())
