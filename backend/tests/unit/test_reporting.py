import numpy as np

from geocore.reporting.document import notes_html
from geocore.reporting.figures import Stage, continuum_removed, fr, render, workflow_figure


def test_french_number_format():
    assert fr(1234.5, 1) == "1 234,5" and fr(None) == "—" and fr(float("nan")) == "—"


def test_continuum_removed_is_one_on_the_hull_and_shows_the_dip():
    wl = np.linspace(2000, 2450, 46)
    spec = 0.4 * (1 - 0.2 * np.exp(-0.5 * ((wl - 2330) / 20) ** 2))
    cr = continuum_removed(wl, spec)
    assert np.isclose(cr[0], 1) and np.isclose(cr[-1], 1) and cr.max() <= 1 + 1e-9
    assert abs(wl[np.argmin(cr)] - 2330) <= 10 and 0.78 < cr.min() < 0.82


def test_notes_are_escaped_and_structured():
    out = notes_html("# Titre\nligne <b>1</b>\n\n- a\n- b & c\n\nfin")
    assert "<h3>Titre</h3>" in out and "&lt;b&gt;1&lt;/b&gt;" in out
    assert "<ul><li>a</li><li>b &amp; c</li></ul>" in out and "<p>fin</p>" in out


def test_workflow_figure_renders_png_and_svg():
    fig = workflow_figure([("Module 4", [Stage("Graines", "18", "data"),
                                         Stage("Propagation", "SAM 3°"),
                                         Stage("Polygones", "12", "output")])])
    assert render(fig, "png", 60)[:8] == b"\x89PNG\r\n\x1a\n"
    assert b"<svg" in render(fig, "svg")[:2000]
