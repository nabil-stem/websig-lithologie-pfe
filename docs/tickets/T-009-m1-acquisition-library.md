# T-009 — PFE 1 / M1: acquisition library (EMIT via CMR, Sentinel-2 via STAC, resilient download)

- **Milestone:** PFE 1 Modules 1–2 (spec: « Interrogation programmatique des APIs (Copernicus, NASA Earthdata…) »,
  « gérant les coupures réseau et vérifiant l'intégrité des données à la réception »)
- **Assignee:** Codex A — reviewed by Claude. In parallel: Codex B edits `frontend/`, Claude edits `backend/app/**`,
  `docker-compose.yml`, `backend/Dockerfile`. **You only create files under `backend/geocore/acquisition/` and
  `backend/tests/unit/test_acq_*.py`.**

## Goal
Pure library (no FastAPI/Celery/`app` imports) used by Claude's `/api/data/*` routes and the `m1.acquire` task.

## Facts (verified 2026-11-29)
- NASA CMR (public, no auth): `GET https://cmr.earthdata.nasa.gov/search/granules.json?short_name=EMITL3RFL&version=002&bounding_box=w,s,e,n&temporal=a,b&page_size=200`.
  Entries have `title`, `time_start`, `cloud_cover`, `polygons` (lat lon pairs, space separated) or `boxes`,
  `granule_size` (MB, may be absent), `links` (data URL ends with `.nc`, rel `.../data#`). For checksums use the UMM-G
  endpoint `https://cmr.earthdata.nasa.gov/search/granules.umm_json?concept_id=<id>` → `RelatedUrls`/`DataGranule.ArchiveAndDistributionInformation[].Checksum {Value, Algorithm}` and `Size/SizeUnit` (use when present).
  Example over Benguerir: `EMIT_L3_RFL_002_20231127T140054` (cloud 0). The local Khouribga granule is `EMIT_L3_RFL_002_20220819T140214`.
- EMIT data URLs on `data.lpdaac.earthdatacloud.nasa.gov` require Earthdata Login. Support **bearer token**
  (`Authorization: Bearer <token>`; keep the header across the LP DAAC → URS → S3 redirects ONLY for
  `*.earthdata.nasa.gov`/`*.earthdatacloud.nasa.gov` hosts — never leak it to other hosts) and **netrc** (requests'
  default). Never log the token.
- Earth Search STAC (public): `POST https://earth-search.aws.element84.com/v1/search` with
  `{"collections":["sentinel-2-l2a"],"bbox":[…],"datetime":"a/b","limit":100}`. Items: `id` like `S2A_29SNR_20231127_0_L2A`,
  `properties.datetime`, `eo:cloud_cover`, `mgrs:utm_zone`, `s2:processing_baseline`, `earthsearch:boa_offset_applied`,
  `proj:epsg` (or `proj:code`), `geometry`; assets (public HTTPS COGs): `blue`=B02, `green`=B03, `red`=B04,
  `rededge1`=B05, `rededge2`=B06, `rededge3`=B07, `nir`=B08, `nir08`=B8A, `swir16`=B11, `swir22`=B12, `scl`=SCL.
  Reflectance: if `earthsearch:boa_offset_applied` is true → ρ = DN / 10000; else if processing baseline ≥ 04.00 →
  ρ = (DN − 1000) / 10000; else DN / 10000. DN 0 = nodata.
- Existing code to reuse (read-only): `geocore/io/scene.py` (`RasterStack`, `write_scene`), `geocore/io/emit.py`
  (`read_emit_l3`), `geocore/io/sentinel2.py` (`S2_FUSION_BANDS`, band wavelengths), `geocore/m3_coregistration/grid.py`
  (`snap_bounds`). Transform tuples are **rasterio Affine order** (CLAUDE.md §4).

## Files to create
- `backend/geocore/acquisition/__init__.py`, `cmr_emit.py`, `stac_s2.py`, `download.py`, `pairs.py`
- `backend/tests/unit/test_acq_*.py`

## Interface

```python
# cmr_emit.py
@dataclass
class EmitGranule:
    id: str; datetime: str; cloud_cover: float | None; footprint: dict  # GeoJSON Polygon (lon, lat)
    coverage_pct: float          # % of the query bbox covered by the footprint (shapely, in degrees is fine)
    data_url: str | None         # reflectance .nc
    size_bytes: int | None; checksum: str | None; checksum_algorithm: str | None
def search_emit(bbox, date_from: str, date_to: str, *, max_cloud: float = 100, session=None,
                short_name="EMITL3RFL", version="002", with_checksums: bool = True) -> list[EmitGranule]

# stac_s2.py
@dataclass
class S2Item:
    id: str; datetime: str; cloud_cover: float | None; footprint: dict; coverage_pct: float
    epsg: int; mgrs: str; boa_offset_applied: bool | None; processing_baseline: str | None
    assets: dict[str, str]       # band name (B02…B12, SCL) → href
def search_s2(bbox, date_from, date_to, *, max_cloud=100, session=None) -> list[S2Item]
def read_s2_window(items: list[S2Item], bounds_wgs84, *, crs: str | None = None, resolution_m: float = 10.0,
                   bands=S2_FUSION_BANDS, progress=None, max_retries: int = 3) -> RasterStack
    # Output grid: bounds projected to `crs` (default: EPSG of the first item) snapped OUTWARD to resolution_m.
    # For every band and every item (same date → several MGRS tiles), read ONLY the needed window over HTTP
    # (rasterio with GDAL vsicurl; set GDAL_HTTP_MAX_RETRY / GDAL_HTTP_RETRY_DELAY / GDAL_DISABLE_READDIR_ON_OPEN=EMPTY_DIR /
    # CPL_VSIL_CURL_ALLOWED_EXTENSIONS=.tif in a rasterio.Env) and reproject it onto the output grid
    # (nearest for 20 m bands and SCL, nearest for 10 m on an aligned grid); mosaic = first valid value.
    # Apply the reflectance rule above per item; quality = SCL (uint8). progress(fraction, "sentinel2", "B04 2/11").

# download.py
class DownloadError(Exception): ...
def download_file(url, dest: Path, *, session=None, bearer_token: str | None = None, expected_size: int | None = None,
                  checksum: str | None = None, checksum_algorithm: str | None = None, chunk_size=4 << 20,
                  max_retries: int = 5, backoff_s: float = 2.0, progress=None) -> dict
    # Writes dest.with_suffix(dest.suffix + ".part"), RESUMES with `Range: bytes=<n>-` after a network error (accept
    # 206; if server answers 200, restart from 0), exponential backoff, verifies size and checksum (MD5/SHA-256/…
    # hashlib names, case-insensitive), then atomic rename. Already complete + verified → no network call.
    # Returns {"path", "bytes", "checksum_verified": bool, "resumed": bool, "attempts": int}.
    # progress(fraction, "download", "312 / 985 Mo").

# pairs.py
@dataclass
class ScenePair:
    emit_id: str; s2_ids: list[str]; gap_hours: float; emit_cloud: float | None; s2_cloud_max: float | None
    coverage_pct: float; score: float      # lower is better
def recommend_pairs(emit: list[EmitGranule], s2: list[S2Item], *, max_gap_days: float = 5) -> list[ScenePair]
    # For each EMIT granule, group S2 items by acquisition date; pick the date with the smallest |Δt| (≤ max_gap_days).
    # score = gap_hours/24 + (emit_cloud or 0)/20 + (s2_cloud_max or 0)/20 + (100 - coverage_pct)/10. Sort by score.
```

## Tests (offline, < 30 s, no internet)
- CMR and STAC parsing from small JSON fixtures written in the tests (copy the field names above).
- `download_file` against a **local `http.server` thread** you start in the test that supports Range and can be told
  to drop the connection mid-stream once: assert resume (206) + final checksum; wrong checksum → DownloadError and
  no final file; bearer header sent to an allowed host and NOT forwarded after a redirect to another host
  (use two local ports with a redirect, treat `127.0.0.1` as allowed via a parameter `auth_hosts` default
  `(".earthdata.nasa.gov", ".earthdatacloud.nasa.gov")`).
- `read_s2_window` with two local GeoTIFF "tiles" (written in tmp, opened by path instead of URL — make the
  opener injectable) checks: mosaic, 20 m → 10 m nearest, both offset rules, SCL, snapped grid.
- `recommend_pairs` ordering and the multi-tile grouping.
- Run: `cd backend; .venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_acq_cmr.py tests/unit/test_acq_stac.py tests/unit/test_acq_download.py tests/unit/test_acq_pairs.py`
  and `.venv\Scripts\python.exe -m ruff check geocore/acquisition tests/unit` (expand files explicitly: PowerShell does
  not expand `*`). Use `requests` (already installed). No new dependencies.

## Notes (delegate fills in)

Delegate: Claude sub-agent (general-purpose). No commit.

**Files created**
- `backend/geocore/acquisition/__init__.py`, `cmr_emit.py`, `stac_s2.py`, `download.py`, `pairs.py`
- `backend/tests/unit/test_acq_cmr.py`, `test_acq_stac.py`, `test_acq_download.py`, `test_acq_pairs.py`

**Commands (from `backend/`)**
- `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_acq_cmr.py tests/unit/test_acq_stac.py tests/unit/test_acq_download.py tests/unit/test_acq_pairs.py`
  → `20 passed, 1 warning in 6.07s` (the warning is starlette's httpx deprecation from `tests/conftest.py`, not ours).
- `.venv\Scripts\python.exe -m ruff check geocore/acquisition tests/unit` → `All checks passed!`
- At first `requests` was not installed in `.venv` or declared in `pyproject.toml`. The orchestrator then
  added it (pyproject + requirements.lock); the delegate did not touch those files.

**Deviations / additions (all additive, interface otherwise as written)**
1. `EmitGranule.size_exact: bool = False` (last field, has a default). `size_bytes` comes from UMM-G
   `SizeInBytes` when present (exact). Otherwise it comes from `Size`/`SizeUnit` or the JSON `granule_size` MB,
   which are rounded values. Pass `size_bytes` as `download_file(expected_size=…)` **only when `size_exact`**,
   or the strict size check fails on a rounded MB value. The checksum is the integrity check that counts.
2. `read_s2_window(..., opener=None)`: injectable `href → rasterio dataset` (the ticket asks for this; default
   `rasterio.open`, which turns https URLs into `/vsicurl/`). Python-level retry with backoff on
   `RasterioIOError` (`max_retries`, delay `stac_s2.RETRY_DELAY_S * 2**k`), in addition to the GDAL_HTTP_* env.
   Items are mosaicked in the order given (first valid value wins), so sort them before calling if a
   preference applies. `quality` is None when no item has an SCL asset. Progress is reported per band
   (`"B04 3/11"`, with SCL as the last step) and then `progress(1.0, …)`.
3. `download_file(..., auth_hosts=DEFAULT_AUTH_HOSTS)`: suffix match on the hostname (`.earthdata.nasa.gov`
   matches the domain and its subdomains, never `evilearthdata.nasa.gov`). An entry with a port
   (`"127.0.0.1:8080"`) must match `host:port` exactly. The tests use this because two local servers share
   host 127.0.0.1. Redirects are followed by hand (max 10). The token is sent to a hop only if that hop and
   every earlier hop are allowed hosts, so it never goes to S3 or to any host after the chain leaves the
   allowed set. On other hosts requests' netrc default still applies. The token is never logged, and
   errors and logs show URLs without their query string (no presigned S3 signatures).
   `max_retries` = retries after the first attempt (`attempts` ≤ max_retries + 1). Retried: connection
   errors and timeouts, truncated bodies, HTTP 408/425/429/5xx. Any other 4xx raises at once. A 416 on a
   complete `.part` counts as done. `checksum` and `checksum_algorithm` must be given together; an unknown
   algorithm raises DownloadError before any request. If `dest` exists and passes the given checks (or no
   checks are given), the call returns `attempts: 0` with no network call. "Mo" in progress = 10^6 bytes.
4. `recommend_pairs(..., bbox=None)`: the joint coverage (EMIT ∩ union of the S2 tiles ∩ query bbox) cannot
   be computed without the query bbox. With `bbox` it is exact (shapely, degrees). Without it, it falls back
   to the upper bound `min(emit.coverage_pct, min(100, Σ s2.coverage_pct))`. **Claude's route should pass
   `bbox`.** S2 items are grouped by UTC calendar date. The date's gap is the smallest |Δt| over its tiles.
   Ties are broken by `emit_id`.
5. `EmitGranule.footprint` is a GeoJSON Polygon, or a MultiPolygon if CMR returns several disjoint
   polygons/boxes (union). Granules with unknown cloud cover are kept by the `max_cloud` filter (both CMR
   and STAC). If the UMM-G checksum lookup fails, the search still returns with `checksum=None`
   (warning logged). It is batched: one request per 100 concept ids. Bare dates `YYYY-MM-DD` become
   `T00:00:00Z` / `T23:59:59Z`. CMR pages through `CMR-Search-After`; STAC follows `next` links (POST body
   or GET).
6. Shared helpers (`validate_bbox`, `temporal_bounds`, `parse_datetime`, `coverage_pct`) live in
   `cmr_emit.py` to stay within the listed files. `stac_s2.dn_offset(item)` exposes the reflectance rule.

**Open questions**
- Antimeridian-crossing bboxes are not supported (rejected when west ≥ east). This does not matter for Morocco.
- Earth Search `next` links currently use POST with a full `body`. The code also handles `merge: true`
  and GET links, but these paths were tested only against the fixture shape.

## Review (orchestrator fills in)
- Delegated to a Claude sub-agent (Codex quota exhausted). The agent was interrupted by a rate limit and resumed with its context.
- Security review of `download.py`: manual redirects, bearer token only to `*.earthdata(cloud).nasa.gov` and never after leaving them, look-alike hosts rejected, query strings stripped from logs, token redacted from repr. **OK.**
- Integration fixes (orchestrator): `requests` declared as a dependency (it was missing); `EmitGranule.id` is now the **granule name** (`EMIT_L3_RFL_002_…`) with a new `concept_id` used for the UMM-G checksum lookup (ids were CMR concept ids, so acquisition would have failed); `expected_size` is enforced only when `size_exact`; `bbox` is passed to `recommend_pairs`; **parallel S2 window reads** (thread-local GDAL env, 8 threads; Benguerir mine area acquired in 15 s).
- Live check: Benguerir search in 2.4 s; the top pair is EMIT 27/11/2023 + S2A same day, 99 % joint coverage.
- Decision: **accepted with fixes**.
