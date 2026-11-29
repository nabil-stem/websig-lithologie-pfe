"""Construire les scènes préparées de Khouribga à partir des produits locaux."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np
from netCDF4 import Dataset
from rasterio.warp import transform_bounds

from app.schemas.scene import SceneProduct
from geocore.io import RasterStack, read_emit_l3, read_s2_l2a, write_scene


def _report(path: Path, stack: RasterStack) -> None:
    SceneProduct.model_validate_json(path.read_text(encoding="utf-8"))
    size_bytes = sum(item.stat().st_size for item in path.parent.iterdir() if item.is_file())
    # Count one band at a time to avoid a full-cube boolean temporary.
    finite_count = sum(np.count_nonzero(np.isfinite(band)) for band in stack.data)
    finite_fraction = finite_count / stack.data.size
    print(f"{path.parent.name}: shape={stack.data.shape}, size_bytes={size_bytes}, "
          f"finite_fraction={finite_fraction:.6f}, good_bands={np.count_nonzero(stack.good)}, "
          "manifest=valide", flush=True)
    print(f"  {path}", flush=True)


def main() -> None:
    sites_path = Path(__file__).resolve().parents[1] / "app" / "resources" / "sites.json"
    sites = json.loads(sites_path.read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", choices=sorted(sites), required=True)
    parser.add_argument("--emit", type=Path, required=True)
    parser.add_argument("--s2-safe-dir", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--crs", default="EPSG:32629")
    args = parser.parse_args()
    bbox = tuple(sites[args.site]["bbox"])
    west, south, east, north = bbox
    roi = {"type": "Polygon", "coordinates": [[
        [west, south], [east, south], [east, north], [west, north], [west, south],
    ]]}
    with Dataset(args.emit) as ds:
        acquired_at = datetime.fromisoformat(ds.getncattr("time_coverage_start"))
    emit_id = f"emit_{acquired_at.strftime('%Y%m%dT%H%M%S')}_{args.site}"
    stack = read_emit_l3(args.emit, bbox)
    path = write_scene(
        args.data_dir / "interim", emit_id, stack, sensor="EMIT", kind="hsi",
        acquired_at=acquired_at.isoformat(), roi_geojson=roi, data_dir=args.data_dir,
    )
    _report(path, stack)
    del stack
    stack = read_s2_l2a(
        args.s2_safe_dir, transform_bounds("EPSG:4326", args.crs, *bbox), crs=args.crs,
    )
    s2_time = "20220819T110619"
    path = write_scene(
        args.data_dir / "interim", f"s2b_{s2_time}_{args.site}", stack,
        sensor="SENTINEL2", kind="msi", acquired_at="2022-08-19T11:06:19Z",
        roi_geojson=roi, data_dir=args.data_dir,
    )
    _report(path, stack)


if __name__ == "__main__":
    main()
