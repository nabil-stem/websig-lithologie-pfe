"""PFE 1 Celery task: acquire (EMIT download / Sentinel-2 windowed COG read) and prepare scenes.

Sentinel-2: only the ROI window of each band is read from the public COGs (HTTP range requests),
so no 1 GB tile is downloaded. EMIT: the reflectance granule is downloaded once (resumable,
size + checksum verified), then clipped to the ROI on its native grid. Both end as prepared scenes
in data/interim (SceneProduct contract) consumed unchanged by Modules 3 and 4.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.core.config import get_settings
from app.services.catalog import earthdata_status, http_session
from app.worker.celery_app import celery_app
from app.worker.tasks.progress import celery_progress
from geocore.acquisition.cmr_emit import parse_datetime, search_emit
from geocore.acquisition.composite import composite_s2
from geocore.acquisition.download import download_file
from geocore.acquisition.stac_s2 import read_s2_window, search_s2
from geocore.io.clip import clip_to_polygon
from geocore.io.emit import read_emit_l3
from geocore.io.scene import write_scene


def _roi(bbox) -> dict:
    w, s, e, n = bbox
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


def _stamp(iso: str) -> str:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%Y%m%dT%H%M%S")


def _window(iso: str, days: int = 1) -> tuple[str, str]:
    d = datetime.fromisoformat(iso.replace("Z", "+00:00")).date()
    return (d - timedelta(days=days)).isoformat(), (d + timedelta(days=days)).isoformat()


def s2_id_date(s2_id: str) -> str:
    # S2A_29SNR_20231127_0_L2A → 2023-11-27
    stamp = s2_id.split("_")[2]
    return f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"


def reference_item(items, days: list[str], emit_id: str | None, min_coverage: float = 50.0):
    """Item giving the composite its grid (EPSG) and acquisition time.

    Among the dates whose tiles cover at least ``min_coverage`` % of the area (summed per date,
    capped at 100), the one nearest to EMIT (else the middle one); if no date reaches it, the
    best-covered date. A date nearest in time but covering 3 % of the area (orbit edge, seen at
    Youssoufia) would otherwise give the composite a misleading date.
    """
    coverage: dict[str, float] = {}
    for item in items:
        day = s2_id_date(item.id)
        coverage[day] = min(100.0, coverage.get(day, 0.0) + (item.coverage_pct or 0.0))
    candidates = ([day for day in days if coverage.get(day, 0.0) >= min_coverage]
                  or [max(days, key=lambda day: coverage.get(day, 0.0))])
    if emit_id:
        target = parse_datetime(emit_date_from_id(emit_id))
        pool = [i for i in items if s2_id_date(i.id) in candidates]
        return min(pool, key=lambda i: (abs(parse_datetime(i.datetime) - target), i.id))
    middle = candidates[len(candidates) // 2]
    return min((i for i in items if s2_id_date(i.id) == middle), key=lambda i: i.id)


def emit_date_from_id(emit_id: str) -> str:
    # EMIT_L3_RFL_002_20231127T140054 → 2023-11-27T14:00:54Z
    stamp = next(p for p in emit_id.split("_") if len(p) == 15 and p[8] == "T")
    return datetime.strptime(stamp, "%Y%m%dT%H%M%S").replace(tzinfo=UTC).isoformat()


@celery_app.task(bind=True, name="m1.acquire")
def acquire_task(self, label: str, bbox: list[float], emit_id: str | None,
                 s2_ids: list[str], roi: dict | None = None,
                 s2_composite: str = "median") -> dict:
    report = celery_progress(self)
    settings = get_settings()
    interim, raw = settings.interim_dir, settings.data_dir / "raw"
    session = http_session()
    scenes: list[str] = []
    roi_geojson = roi or _roi(bbox)
    kept: dict[str, float] = {}

    def clip(stack, scene_id):
        if roi is None:
            return stack
        stack, fraction = clip_to_polygon(stack, roi)
        kept[scene_id] = round(fraction, 4)
        return stack

    share_s2 = 0.35 if emit_id else 0.95

    # --- Sentinel-2 (public COGs, windowed read) ------------------------------------------
    # One date: mosaic of its MGRS tiles (quality = SCL). Several dates (EMIT-first search):
    # cloud-free per-pixel composite (quality = uint16 bitmask of the dates used).
    if s2_ids:
        report(0.01, "sentinel2", "Recherche des tuiles Sentinel-2")
        days = sorted({s2_id_date(i) for i in s2_ids})
        found = search_s2(bbox, days[0], days[-1], session=session)
        items = [i for i in found if i.id in s2_ids]
        missing = sorted(set(s2_ids) - {i.id for i in items})
        if missing:
            raise ValueError("Scènes Sentinel-2 introuvables dans le catalogue : "
                             + ", ".join(missing))
        on_progress = lambda p, step, msg="": report(0.02 + share_s2 * p, step, msg)  # noqa: E731
        composite = None
        if len(days) == 1:
            stack = read_s2_window(items, bbox, progress=on_progress)
            reference = items[0]
            sat = reference.id.split("_")[0].lower()
        else:
            reference = reference_item(items, days, emit_id)
            composite = composite_s2(items, bbox, method=s2_composite,
                                     crs=f"EPSG:{reference.epsg}", progress=on_progress)
            stack = composite.stack
            sat = "s2comp"
        scene_id = f"{sat}_{_stamp(reference.datetime)}_{label}"
        write_scene(interim, scene_id, clip(stack, scene_id), sensor="SENTINEL2", kind="msi",
                    acquired_at=reference.datetime, roi_geojson=roi_geojson,
                    data_dir=settings.data_dir)
        prov = raw / "sentinel2" / scene_id
        prov.mkdir(parents=True, exist_ok=True)
        provenance = {
            "items": [{"id": i.id, "datetime": i.datetime, "cloud_cover": i.cloud_cover,
                       "assets": i.assets, "boa_offset_applied": i.boa_offset_applied,
                       "processing_baseline": i.processing_baseline} for i in items],
            "source": settings.stac_url, "bbox": bbox,
            "acquired": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        if composite is not None:
            provenance["composite"] = {
                "method": composite.method, "dates": composite.dates,
                "quality_bits": {str(bit): day for bit, day in enumerate(composite.dates)},
                "clear_fraction": dict(zip(composite.dates,
                                           (round(f, 4) for f in composite.clear_fraction),
                                           strict=True)),
                "covered_fraction": round(composite.covered_fraction, 4),
                "reference_date": s2_id_date(reference.id),
            }
        (prov / "provenance.json").write_text(json.dumps(provenance, indent=2), "utf-8")
        scenes.append(scene_id)

    # --- EMIT (authenticated download, resumable, verified) ----------------------------------
    if emit_id:
        if earthdata_status() == "missing":
            raise PermissionError(
                "Téléchargement EMIT impossible : aucun jeton NASA Earthdata configuré sur le "
                "serveur (WEBSIG_EARTHDATA_TOKEN dans .env, voir docs/EXPLOITATION.md).")
        start = 0.02 + share_s2 if s2_ids else 0.02
        report(start, "emit", "Recherche de la granule EMIT")
        d_from, d_to = _window(emit_date_from_id(emit_id))
        granule = next((g for g in search_emit(bbox, d_from, d_to, session=session)
                        if g.id == emit_id), None)
        if granule is None or not granule.data_url:
            raise ValueError(f"Granule EMIT introuvable ou sans lien de données : {emit_id}")
        dest = raw / "emit" / emit_id / Path(granule.data_url).name
        dest.parent.mkdir(parents=True, exist_ok=True)
        token = settings.earthdata_token.get_secret_value() if settings.earthdata_token else None
        info = download_file(
            granule.data_url, dest, session=session, bearer_token=token,
            # CMR sizes in MB are rounded: only an exact byte count may be enforced strictly;
            # the checksum is the real integrity check.
            expected_size=granule.size_bytes if granule.size_exact else None,
            checksum=granule.checksum,
            checksum_algorithm=granule.checksum_algorithm,
            progress=lambda p, step, msg="": report(start + 0.5 * (1 - start) * p, "emit", msg))
        (dest.parent / "download.json").write_text(json.dumps({
            **{k: v for k, v in info.items() if k != "path"}, "url": granule.data_url,
            "granule": emit_id, "downloaded": datetime.now(UTC).isoformat(timespec="seconds"),
        }, indent=2), "utf-8")
        report(start + 0.5 * (1 - start), "preparation", "Découpage EMIT sur l'emprise")
        stack = read_emit_l3(dest, tuple(bbox))
        scene_id = f"emit_{_stamp(granule.datetime)}_{label}"
        write_scene(interim, scene_id, clip(stack, scene_id), sensor="EMIT", kind="hsi",
                    acquired_at=granule.datetime, roi_geojson=roi_geojson,
                    data_dir=settings.data_dir)
        scenes.append(scene_id)

    report(1.0, "terminé", f"{len(scenes)} scène(s) préparée(s)")
    return {"scenes": scenes, "roi": "polygone" if roi else "rectangle",
            "fraction_in_roi": kept}
