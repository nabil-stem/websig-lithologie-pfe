"""Does accepting cloudy Sentinel-2 scenes help the cloud-free composite?

For the best EMIT granule of each site, the Sentinel-2 dates of the composite window are gathered
with a scene-level cloud cap of 20 % (current behaviour: the search's cap) and of 80 % (pixels are
masked by SCL anyway), then composited at 60 m to measure the share of the area with at least one
clear observation. Usage (backend venv): python lab/pipeline/s2_cloud_cap.py out.csv
"""
import csv
import sys

from app.services.catalog import http_session
from app.services.sites import load_sites
from geocore.acquisition import composite_s2, recommend_pairs, search_emit, search_s2

PERIOD = ("2022-08-01", "2025-12-31")
session = http_session()
rows = []
for site_id in ("khouribga-center", "benguerir-center", "youssoufia", "fes-prerif", "azrou"):
    bbox = load_sites()[site_id]["bbox"]
    emit = search_emit(bbox, *PERIOD, max_cloud=20, session=session)
    for cap in (20, 80):
        s2 = search_s2(bbox, "2022-07-20", "2026-01-10", max_cloud=cap, session=session)
        pairs = [p for p in recommend_pairs(emit, s2, bbox=bbox) if p.eligible]
        for pair in pairs[:3]:                       # the 3 best EMIT granules of the site
            items = [i for i in s2 if i.id in pair.s2_ids]
            result = composite_s2(items, bbox, resolution_m=60.0)
            rows.append({"site": site_id, "emit": pair.emit_id[-15:], "s2_cloud_cap": cap,
                         "dates": len(pair.s2_dates), "window_days": pair.window_days,
                         "clear_by_date": [round(c, 3) for c in result.clear_fraction],
                         "covered": round(result.covered_fraction, 4)})
            print(rows[-1], flush=True)
with open(sys.argv[1], "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
