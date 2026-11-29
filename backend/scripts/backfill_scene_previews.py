"""Add overviews + a light preview COG (and refresh the checksum) to already prepared scenes.

Usage: python scripts/backfill_scene_previews.py <data_dir>   (Docker: /data)
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from geocore.io.scene import ensure_scene_extras  # noqa: E402


def main(data_dir: str) -> int:
    for manifest in sorted((Path(data_dir) / "interim").glob("*/manifest.json")):
        t = time.perf_counter()
        done = ensure_scene_extras(manifest.parent)
        print(f"{manifest.parent.name}: {done} ({time.perf_counter() - t:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else "../data"))
