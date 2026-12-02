"""Site catalogue: built-in validity, operator overrides (add, replace, hide), loud failures."""

import json

import pytest

from app.services.sites import (
    BUILTIN_SITES_FILE,
    SiteCatalogError,
    load_sites,
    read_catalog,
)

YOUSSOUFIA = {"name": "Youssoufia", "basin": "Gantour", "bbox": [-8.58, 32.14, -8.32, 32.31]}


def _write(tmp_path, payload, name="sites.json"):
    path = tmp_path / name
    path.write_text(json.dumps(payload) if not isinstance(payload, str) else payload, "utf-8")
    return path


def test_builtin_catalogue_is_valid_and_covers_the_requested_regions():
    sites = read_catalog()
    requested = {"khouribga-center", "benguerir-center", "youssoufia", "fes-prerif", "azrou"}
    assert requested <= set(sites)
    assert all(s.status == "provisional" for k, s in sites.items()
               if k in {"youssoufia", "fes-prerif", "azrou"})
    assert sites["khouribga-center"].status == "validated"
    # The id is the default acquisition label: it must satisfy AcquireRequest.label.
    from app.schemas.acquisition import AcquireRequest
    for sid, site in sites.items():
        AcquireRequest(label=sid, bbox=site.bbox, s2_ids=["S2A_29SNR_20231127_0_L2A"])


def test_operator_file_adds_replaces_and_hides(tmp_path):
    extra = _write(tmp_path, {
        "safi-coast": {**YOUSSOUFIA, "name": "Safi", "bbox": [-9.3, 32.2, -9.1, 32.4]},
        "azrou": {**YOUSSOUFIA, "name": "Azrou (élargi)", "bbox": [-5.4, 33.3, -5.1, 33.6]},
        "khouribga-demo": None,
    })
    sites = read_catalog(extra=extra)
    assert sites["safi-coast"].name == "Safi" and sites["safi-coast"].status == "validated"
    assert sites["azrou"].name == "Azrou (élargi)" and sites["azrou"].geology is None
    assert "khouribga-demo" not in sites and "khouribga" in sites


@pytest.mark.parametrize(("payload", "message"), [
    ("{not json", "JSON invalide"),
    ([1, 2], "objet {identifiant: site}"),
    ({"Bad Id": YOUSSOUFIA}, "« Bad Id » invalide — id"),
    ({"too-big": {**YOUSSOUFIA, "bbox": [-9.0, 31.0, -7.0, 33.0]}}, "Emprise trop grande"),
    ({"reversed": {**YOUSSOUFIA, "bbox": [-8.3, 32.1, -8.5, 32.3]}}, "Emprise invalide"),
    ({"typo": {**YOUSSOUFIA, "bassin": "x"}}, "bassin"),
    ({"status": {**YOUSSOUFIA, "status": "maybe"}}, "status"),
    ({"scalar": 3}, "un objet est attendu"),
])
def test_malformed_operator_file_fails_with_file_and_site(tmp_path, payload, message):
    extra = _write(tmp_path, payload)
    with pytest.raises(SiteCatalogError) as info:
        read_catalog(extra=extra)
    assert str(extra) in str(info.value) and message in str(info.value)


def test_missing_operator_file_is_an_error(tmp_path):
    with pytest.raises(SiteCatalogError, match="introuvable"):
        read_catalog(extra=tmp_path / "absent.json")


def test_load_sites_reads_the_configured_file(tmp_path, monkeypatch):
    from app.core.config import get_settings

    extra = _write(tmp_path, {"safi-coast": {**YOUSSOUFIA, "bbox": [-9.3, 32.2, -9.1, 32.4]}})
    monkeypatch.setattr(get_settings(), "sites_file", extra)
    load_sites.cache_clear()
    try:
        sites = load_sites()
        assert sites["safi-coast"]["bbox"] == [-9.3, 32.2, -9.1, 32.4]
        assert "id" not in sites["safi-coast"] and "date" not in sites["safi-coast"]
    finally:
        load_sites.cache_clear()
    assert BUILTIN_SITES_FILE.is_file()


def test_api_refuses_to_start_with_a_malformed_site_file(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.core.config import get_settings
    from app.main import app

    monkeypatch.setattr(get_settings(), "sites_file", _write(tmp_path, {"x": {"name": "x"}}))
    load_sites.cache_clear()
    try:
        with pytest.raises(SiteCatalogError, match="« x » invalide"), TestClient(app):
            pass
    finally:
        load_sites.cache_clear()
