"""M5 unmixing: HySime, VCA and the exact FCLS on synthetic mixtures; mineral library matching."""

import numpy as np
import pytest
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import nnls

from geocore.m5_unmixing import (
    convolve,
    fcls,
    hysime,
    identify,
    load_builtin,
    load_folder,
    match_endmembers,
    merge,
    sad_deg,
    vca,
)
from geocore.m5_unmixing.algorithms import nnls_batch
from geocore.m5_unmixing.library import absorption_feature

EMIT_WL = np.linspace(381.0, 2493.0, 285)
EMIT_GOOD = ~(((EMIT_WL > 1320) & (EMIT_WL < 1440)) | ((EMIT_WL > 1796) & (EMIT_WL < 1967)))


def _scene(p=4, bands=80, pixels=6000, noise=1e-3, seed=0):
    """Smooth random endmembers, Dirichlet abundances with p pure pixels at the start."""
    rng = np.random.default_rng(seed)
    e = gaussian_filter1d(rng.random((bands, p)), 4, axis=0) * 0.6 + 0.1
    a = rng.dirichlet(np.full(p, 0.5), pixels).T
    a[:, :p] = np.eye(p)
    y = e @ a + noise * rng.standard_normal((bands, pixels))
    return e, a, y


def _fcls_reference(e, y, delta=1e3):
    aug = np.vstack([delta * np.ones((1, e.shape[1])), e])
    out = np.array([nnls(aug, np.concatenate([[delta], col]), maxiter=5000)[0] for col in y.T]).T
    return out / out.sum(axis=0)


def test_hysime_vca_fcls_recover_a_known_mixture():
    e, a, y = _scene()
    assert hysime(y).n_endmembers == 4
    estimated, indexes = vca(y, 4, seed=1)
    estimated = estimated[:, match_endmembers(estimated, e)]
    assert sad_deg(estimated, e).max() < 1.0               # degrees
    abundances = fcls(estimated, y)
    assert np.sqrt(np.mean((abundances - a) ** 2)) < 0.02
    assert abundances.min() >= 0 and np.allclose(abundances.sum(axis=0), 1)


def test_fcls_is_exact_even_far_outside_the_simplex():
    rng = np.random.default_rng(3)
    e = rng.random((60, 6))
    y = e @ rng.dirichlet(np.full(6, 0.3), 3000).T + 0.05 * rng.standard_normal((60, 3000)) \
        + 0.1 * rng.random((1, 3000))                      # most pixels violate a >= 0
    ours = fcls(e, y)
    reference = _fcls_reference(e, y[:, :200])
    assert np.abs(ours[:, :200] - reference).max() < 1e-5
    objective = lambda ab: np.sum((e @ ab - y[:, :200]) ** 2, axis=0)  # noqa: E731
    assert np.all(objective(ours[:, :200]) <= objective(reference) * (1 + 1e-9))


def test_nnls_batch_satisfies_the_kkt_conditions():
    rng = np.random.default_rng(5)
    m = rng.standard_normal((30, 5))
    b = rng.standard_normal((30, 400))
    x = nnls_batch(m.T @ m, m.T @ b)
    gradient = m.T @ b - m.T @ m @ x
    assert x.min() >= 0
    assert np.abs(gradient[x > 0]).max() < 1e-8           # stationarity on the support
    assert gradient[x == 0].max() < 1e-8                  # no improving direction off it


def test_vca_and_fcls_validate_their_inputs():
    with pytest.raises(ValueError):
        vca(np.ones((5, 3)), 4)
    with pytest.raises(ValueError):
        fcls(np.ones((5, 2)), np.ones((6, 3)))
    with pytest.raises(ValueError):
        hysime(np.full((4, 10), np.nan))


@pytest.fixture(scope="module")
def library():
    return load_builtin()


@pytest.fixture(scope="module")
def emit_refs(library):
    return convolve(library, EMIT_WL[EMIT_GOOD], np.full(EMIT_GOOD.sum(), 8.5))


def test_builtin_library_and_convolution(library, emit_refs):
    assert len(library) == 577 and "Kaolinite CM9" in library.names
    assert "public domain" in library.source
    # Species missing from the splib07a subset, added from splib06a (AVIRIS-convolved).
    for name in ("Montmorillonite SWy-1", "Illite IMt-1.a", "Palygorskite PFL-1 Attapulg",
                 "Fluorapatite WS416", "Buddingtonite GDS85 D-206"):
        assert any(n.startswith(name) for n in library.names), name
    assert library.origins.count("splib06a AVIRIS 2018") == 270
    assert emit_refs.shape == (577, EMIT_GOOD.sum())
    flat = merge(library, library)
    assert len(flat) == 1154 and len(flat.origins) == 1154
    constant = library.__class__(["flat"], library.wavelengths_nm,
                                 np.full((1, library.wavelengths_nm.size), 0.4), "test")
    np.testing.assert_allclose(convolve(constant, EMIT_WL[EMIT_GOOD])[0], 0.4)


@pytest.mark.parametrize("name", ["Kaolinite CM9", "Calcite WS272", "Dolomite HS102.1B",
                                  "Muscovite HS146.1B", "Quartz HS32.1B", "Hematite HS45.3"])
def test_minerals_identify_themselves_with_realistic_noise(library, emit_refs, name):
    rng = np.random.default_rng(len(name))
    i = library.names.index(name)
    noisy = emit_refs[i] * (1 + 0.005 * rng.standard_normal(emit_refs.shape[1]))
    result = identify(noisy, EMIT_WL[EMIT_GOOD], library, convolved=emit_refs)
    assert result.matches[0].mineral == name.split()[0]
    # Quartz and hematite have no SWIR absorption: ranked on the whole spectrum instead.
    assert result.diagnostic == (name.split()[0] not in {"Quartz", "Hematite"})


@pytest.mark.parametrize(("name", "family", "low", "high"), [
    ("Kaolinite CM9", "Al-OH", 2150, 2235),
    ("Calcite WS272", "CO₃ / Mg-OH", 2320, 2360),
    ("Dolomite HS102.1B", "CO₃ / Mg-OH", 2290, 2340),
])
def test_absorption_family_is_read_from_the_position(library, emit_refs, name, family, low,
                                                     high):
    feature = absorption_feature(emit_refs[library.names.index(name)], EMIT_WL[EMIT_GOOD])
    assert feature["family"] == family and low <= feature["position_nm"] <= high
    assert feature["depth"] > 0.04


def test_extra_spectra_folder_in_micrometres(tmp_path, library):
    wl_um = np.linspace(0.4, 2.5, 300)
    np.savetxt(tmp_path / "Montmorillonite_test.txt",
               np.column_stack([wl_um, 0.5 - 0.2 * np.exp(-((wl_um - 2.205) / 0.02) ** 2)]),
               header="wavelength_um reflectance")
    extra = load_folder(tmp_path, library.wavelengths_nm)
    assert extra.names == ["Montmorillonite_test"]
    merged = merge(library, extra)
    refs = convolve(merged, EMIT_WL[EMIT_GOOD])
    result = identify(refs[-1], EMIT_WL[EMIT_GOOD], merged, convolved=refs)
    assert result.matches[0].name == "Montmorillonite_test"


def test_sedimentary_context_keeps_only_basin_minerals_and_each_still_identifies_itself(library):
    from geocore.m5_unmixing.library import SEDIMENTARY_MINERALS, mineral_of, restrict

    sedimentary = restrict(library, SEDIMENTARY_MINERALS)
    assert {mineral_of(n) for n in sedimentary.names} <= SEDIMENTARY_MINERALS
    assert {"Montmorillonite", "Illite", "Palygorskite", "Calcite", "Dolomite", "Gypsum",
            "Fluorapatite"} <= {mineral_of(n) for n in sedimentary.names}
    assert restrict(library, None) is library
    wl = EMIT_WL[EMIT_GOOD]
    refs = convolve(sedimentary, wl, np.full(wl.size, 8.5))
    rng = np.random.default_rng(4)
    wrong = []
    for i, name in enumerate(sedimentary.names):
        if np.isfinite(refs[i]).mean() < 0.9:
            continue
        found = identify(refs[i] * (1 + 0.005 * rng.standard_normal(wl.size)), wl, sedimentary,
                         convolved=refs).matches[0].mineral
        if found != mineral_of(name):
            wrong.append((name, found))
    assert not wrong, wrong


def test_unknown_mineral_context_is_rejected(tmp_path):
    from geocore.m5_unmixing import unmix_cube

    with pytest.raises(ValueError, match="mineral_context"):
        unmix_cube(tmp_path / "x.tif", {"bands": []}, tmp_path, mineral_context="volcanic")
