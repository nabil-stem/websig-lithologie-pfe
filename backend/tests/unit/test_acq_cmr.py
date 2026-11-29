"""CMR EMIT search parsing from small JSON fixtures (fake session, no network)."""

import pytest
import requests

from geocore.acquisition.cmr_emit import (
    CMR_GRANULES_JSON,
    CMR_GRANULES_UMM,
    coverage_pct,
    parse_datetime,
    search_emit,
)

DATA_REL = "http://esipfed.org/ns/fedsearch/1.1/data#"
BASE = "https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/EMITL3RFL.002"


def _entry(concept_id, title, time_start, cloud, polygon=None, boxes=None, size="985.0"):
    entry = {
        "id": concept_id, "title": title, "time_start": time_start, "cloud_cover": cloud,
        "granule_size": size,
        "links": [
            {"rel": DATA_REL, "href": f"s3://lp-prod-protected/{title}/{title}.nc"},
            {"rel": DATA_REL, "href": f"{BASE}/{title}/EMIT_L3_RFLUNCERT_002_x.nc"},
            {"rel": DATA_REL, "href": f"{BASE}/{title}/{title}.nc"},
            {"rel": "http://esipfed.org/ns/fedsearch/1.1/browse#", "href": f"{BASE}/{title}.png"},
            {"rel": DATA_REL, "href": "https://example.org/collection.nc", "inherited": True},
        ],
    }
    if polygon is not None:
        entry["polygons"] = [[polygon]]
    if boxes is not None:
        entry["boxes"] = boxes
    return entry


class FakeResponse:
    def __init__(self, payload, headers=None, status=200):
        self._payload, self.headers, self.status_code = payload, headers or {}, status

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


class FakeSession:
    def __init__(self, pages, umm=None, umm_status=200):
        self.pages, self.umm, self.umm_status, self.calls = list(pages), umm, umm_status, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, dict(params or {}), dict(headers or {})))
        if url == CMR_GRANULES_UMM:
            return FakeResponse({"items": self.umm or []}, status=self.umm_status)
        assert url == CMR_GRANULES_JSON
        payload, response_headers = self.pages.pop(0)
        return FakeResponse({"feed": {"entry": payload}}, response_headers)


# Polygon covering lon [-8, -7], lat [32, 33] as CMR "lat lon" pairs, counter-clockwise.
SQUARE = "32 -8 32 -7 33 -7 33 -8 32 -8"
BBOX = (-7.5, 32.5, -6.5, 33.5)  # quarter overlap with SQUARE


def test_search_parses_footprint_coverage_url_and_checksum():
    title = "EMIT_L3_RFL_002_20231127T140054"
    umm = [{
        "meta": {"concept-id": "G1-LPCLOUD"},
        "umm": {"DataGranule": {"ArchiveAndDistributionInformation": [
            {"Name": "EMIT_L3_RFLUNCERT_002_x.nc", "Size": 1.0, "SizeUnit": "MB",
             "Checksum": {"Value": "ff", "Algorithm": "SHA-512"}},
            {"Name": f"{title}.nc", "SizeInBytes": 1033000000, "Size": 985.1, "SizeUnit": "MB",
             "Checksum": {"Value": "ABCDEF", "Algorithm": "SHA-512"}},
        ]}},
    }]
    session = FakeSession([([_entry("G1-LPCLOUD", title, "2023-11-27T14:00:54.000Z", "0.0",
                                    polygon=SQUARE)], {"CMR-Hits": "1"})], umm=umm)
    granules = search_emit(BBOX, "2023-11-01", "2023-11-30", session=session)
    assert len(granules) == 1
    granule = granules[0]
    assert granule.id == title                      # human-readable granule name
    assert granule.concept_id == "G1-LPCLOUD"      # kept for the UMM-G checksum lookup
    assert granule.datetime == "2023-11-27T14:00:54.000Z"
    assert granule.cloud_cover == 0.0
    assert granule.footprint["type"] == "Polygon"
    lons = sorted({x for x, _ in granule.footprint["coordinates"][0]})
    lats = sorted({y for _, y in granule.footprint["coordinates"][0]})
    assert lons == [-8.0, -7.0] and lats == [32.0, 33.0]  # (lon, lat) order
    assert granule.coverage_pct == pytest.approx(25.0)
    assert granule.data_url == f"{BASE}/{title}/{title}.nc"  # https, not s3, not RFLUNCERT
    assert granule.checksum == "abcdef" and granule.checksum_algorithm == "SHA-512"
    assert granule.size_bytes == 1033000000 and granule.size_exact
    url, params, _ = session.calls[0]
    assert params["short_name"] == "EMITL3RFL" and params["version"] == "002"
    assert params["bounding_box"] == "-7.5,32.5,-6.5,33.5"
    assert params["temporal"] == "2023-11-01T00:00:00Z,2023-11-30T23:59:59Z"
    assert params["page_size"] == 200
    assert session.calls[1][1]["concept_id[]"] == ["G1-LPCLOUD"]


def test_boxes_cloud_filter_sorting_and_no_checksums():
    entries = [
        _entry("G2", "EMIT_L3_RFL_002_20231120T100000", "2023-11-20T10:00:00Z", "80",
               boxes=["32.5 -7.5 33.5 -6.5"]),
        _entry("G3", "EMIT_L3_RFL_002_20231110T100000", "2023-11-10T10:00:00Z", "10",
               boxes=["32.5 -7.5 33.5 -6.5"], size=None),
        _entry("G4", "EMIT_L3_RFL_002_20231105T100000", "2023-11-05T10:00:00Z", None,
               polygon=SQUARE),
    ]
    session = FakeSession([(entries, {})])
    granules = search_emit(BBOX, "2023-11-01", "2023-11-30", max_cloud=50, session=session,
                           with_checksums=False)
    assert [g.concept_id for g in granules] == ["G4", "G3"]  # G2 too cloudy; date order
    assert granules[0].cloud_cover is None  # unknown cloud cover is kept
    assert granules[1].coverage_pct == pytest.approx(100.0)  # box == bbox
    assert granules[1].size_bytes is None and granules[0].size_bytes == 985 * 1024**2
    assert not granules[0].size_exact and granules[0].checksum is None
    assert len(session.calls) == 1  # no UMM-G request


def test_pagination_with_search_after(monkeypatch):
    monkeypatch.setattr("geocore.acquisition.cmr_emit.PAGE_SIZE", 2)
    page1 = [_entry(f"G{i}", f"T{i}", f"2023-11-0{i}T10:00:00Z", "0", polygon=SQUARE)
             for i in (1, 2)]
    page2 = [_entry("G3", "T3", "2023-11-03T10:00:00Z", "0", polygon=SQUARE)]
    session = FakeSession([(page1, {"CMR-Hits": "3", "CMR-Search-After": "tok"}),
                           (page2, {"CMR-Hits": "3"})])
    granules = search_emit(BBOX, "2023-11-01", "2023-11-30", session=session,
                           with_checksums=False)
    assert [g.concept_id for g in granules] == ["G1", "G2", "G3"]
    assert session.calls[1][2] == {"CMR-Search-After": "tok"}


def test_umm_failure_keeps_results():
    session = FakeSession([([_entry("G1", "T1", "2023-11-01T10:00:00Z", "0", polygon=SQUARE)],
                            {})], umm_status=503)
    granules = search_emit(BBOX, "2023-11-01", "2023-11-30", session=session)
    assert len(granules) == 1 and granules[0].checksum is None


def test_helpers_and_validation():
    assert parse_datetime("2023-11-27T11:13:45.123456789Z").microsecond == 123456
    assert parse_datetime("2023-11-27T11:13:45Z").utcoffset().total_seconds() == 0
    assert coverage_pct({}, BBOX) == 0.0
    with pytest.raises(ValueError):
        search_emit((1, 2, 0, 3), "2023-11-01", "2023-11-30", session=FakeSession([]))
