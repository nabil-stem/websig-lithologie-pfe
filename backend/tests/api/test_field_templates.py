"""The templates given to the client (docs/templates) must load through the real import paths."""

from pathlib import Path

import numpy as np

TEMPLATES = Path(__file__).resolve().parents[3] / "docs" / "templates"


def test_field_points_template_imports_as_seeds_in_lambert_nord_maroc(client):
    with open(TEMPLATES / "verite_terrain_modele.csv", "rb") as f:
        r = client.post("/api/processing/seeds/csv", data={"crs": "EPSG:26191"},
                        files={"file": ("terrain.csv", f, "text/csv")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["errors"] == [] and body["rows_read"] == 4
    seeds = body["seeds"]
    assert [s["id"] for s in seeds] == ["KH-0001", "KH-0002", "KH-0003", "KH-0004"]
    assert {s["class_name"] for s in seeds} == {"Phosphate", "Calcaire / dolomie",
                                                "Marne / argile", "Stériles / verses"}
    # Lambert Nord Maroc → WGS 84: inside the Ouled Abdoun (Khouribga) basin.
    for s in seeds:
        assert -7.0 < s["lon"] < -6.5 and 32.6 < s["lat"] < 32.95


def test_sample_spectrum_template_joins_the_mineral_library(tmp_path):
    from geocore.m5_unmixing import convolve, identify, load_builtin, load_folder, merge

    (tmp_path / "Francolite_KH-0001.txt").write_bytes(
        (TEMPLATES / "spectre_echantillon_modele.txt").read_bytes())
    library = load_builtin()
    extra = load_folder(tmp_path, library.wavelengths_nm)
    assert extra.names == ["Francolite_KH-0001"]
    merged = merge(library, extra)
    wl = np.linspace(420, 2450, 120)
    refs = convolve(merged, wl)
    assert np.isfinite(refs[-1]).all()
    assert identify(refs[-1], wl, merged, convolved=refs).matches[0].name == "Francolite_KH-0001"
