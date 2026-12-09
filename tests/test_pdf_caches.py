"""The caches that make a rebuild fast must not change what it draws."""
import os
import re
import sys
from pathlib import Path

import pytest
from PIL import Image

from src import pdf_builder, pdf_utils


def _normalized(path: Path) -> bytes:
    """The PDF's bytes without what differs on every build anyway."""
    data = re.sub(rb"/CreationDate \([^)]*\)", b"", path.read_bytes())
    return re.sub(rb"/ID \[<[0-9A-F]+><[0-9A-F]+>\]", b"", data)


def test_cached_static_fonts_draw_exactly_what_the_variable_font_did(tmp_path, monkeypatch):
    sections = ["# שער", "## כותרת\nפסקה עם **מילה מודגשת** ו-English words, 3.2 ו-T = 1.5.\n- סעיף **Bold term**: הסבר."]
    cached = pdf_builder.build_pdf(sections, tmp_path / "cached.pdf", chapter_titles=["פרק"])

    def variable_font(pdf):  # how the fonts were registered before the cache: cut on every build
        for style, weight in pdf_builder._FONT_WEIGHTS.items():
            pdf.add_font(pdf_builder.FONT_FAMILY, style=style, fname=str(pdf_builder.FONT_PATH),
                         variations={"wght": weight})
        if pdf_builder.FALLBACK_FONT_PATH.exists() and pdf_builder.FALLBACK_BOLD_PATH.exists():
            pdf.add_font(pdf_builder.FALLBACK_FAMILY, style="", fname=str(pdf_builder.FALLBACK_FONT_PATH))
            pdf.add_font(pdf_builder.FALLBACK_FAMILY, style="B", fname=str(pdf_builder.FALLBACK_BOLD_PATH))
            pdf.set_fallback_fonts([pdf_builder.FALLBACK_FAMILY])

    monkeypatch.setattr(pdf_builder, "_register_font", variable_font)
    variable = pdf_builder.build_pdf(sections, tmp_path / "variable.pdf", chapter_titles=["פרק"])
    assert _normalized(cached) == _normalized(variable)


def test_remembered_widths_are_the_measured_ones():
    pdf = pdf_builder.NotebookPDF()
    pdf_builder._register_font(pdf)
    pdf.add_page()
    for ltr in (False, True, False):
        pdf_builder._shaping(pdf, ltr)
        for text, bold in [("שלום עולם", False), ("Deep Learning", True), ("T = 1.5", False)]:
            width = pdf_builder._text_width(pdf, text, bold, 11.5)
            pdf.set_font(pdf_builder.FONT_FAMILY, style="B" if bold else "", size=11.5)
            assert width == pdf_builder._text_width(pdf, text, bold, 11.5) == pdf.get_string_width(text)


@pytest.fixture
def math_cache(tmp_path, monkeypatch):
    """An empty math disk cache, and a way to start over as a new run would."""
    monkeypatch.setattr(pdf_builder, "_math_dir", lambda: tmp_path / "math")

    def new_run():
        monkeypatch.setattr(pdf_builder, "_math_index", None)
        monkeypatch.setattr(pdf_builder, "_inline_math_cache", {})

    new_run()
    return new_run


def test_math_images_come_from_the_disk_cache_on_the_next_run(math_cache, monkeypatch, tmp_path):
    formula = pdf_builder._render_math_image(r"\frac{1}{T} \sum_{t=1}^{T} x_t")
    inline = pdf_builder._render_inline_math(r"\sigma(n_i)", 11.5, bold=True, underline=True)
    assert pdf_builder._render_math_image(r"\frac{") is None  # still falls back to text
    assert pdf_builder._render_inline_math(r"\frac{", 11.5) is None
    assert formula and inline and len(list((tmp_path / "math").iterdir())) == 4

    math_cache()

    def no_parsing(*_):
        raise AssertionError("parsed again instead of using the cache")

    monkeypatch.setattr(pdf_builder, "_parse_math", no_parsing)
    monkeypatch.setattr(pdf_builder, "_draw_formula_png", no_parsing)
    assert pdf_builder._render_math_image(r"\frac{1}{T} \sum_{t=1}^{T} x_t") == formula
    assert pdf_builder._render_inline_math(r"\sigma(n_i)", 11.5, bold=True, underline=True) == inline
    assert pdf_builder._render_math_image(r"\frac{") is None
    assert pdf_builder._render_inline_math(r"\frac{", 11.5) is None


def test_a_new_render_version_draws_math_again(math_cache, monkeypatch):
    first = pdf_builder._render_math_image(r"a^2 + b^2")
    math_cache()
    monkeypatch.setattr(pdf_builder, "_MATH_RENDER_VERSION", pdf_builder._MATH_RENDER_VERSION + 1)
    again = pdf_builder._render_math_image(r"a^2 + b^2")
    assert again[0] != first[0] and again[1:] == first[1:]


def test_jpeg2000_figures_become_jpeg_or_png(tmp_path):
    Image.frombytes("RGB", (64, 48), os.urandom(64 * 48 * 3)).convert("RGBA").save(tmp_path / "opaque.jp2")
    Image.new("RGBA", (64, 48), (200, 30, 30, 0)).save(tmp_path / "clear.jp2")

    opaque = pdf_utils.embeddable_figure(tmp_path / "opaque.jp2")
    clear = pdf_utils.embeddable_figure(tmp_path / "clear.jp2")
    assert opaque == tmp_path / "opaque.jpg" and Image.open(opaque).size == (64, 48)
    assert clear == tmp_path / "clear.png" and Image.open(clear).mode == "RGBA"  # see-through stays so
    assert pdf_utils.embeddable_figure(tmp_path / "opaque.jp2") == opaque  # made once
    assert pdf_utils.embeddable_figure(tmp_path / "figure.png") == tmp_path / "figure.png"


def test_a_formula_is_drawn_exactly_as_before_the_cache(math_cache):
    """Same pixels and size as the pyplot savefig it replaced, so pages break where they did."""
    import io
    import matplotlib.pyplot as plt

    latex = r"\frac{1}{T} \sum_{t=1}^{T} x_t"
    r, g, b = pdf_builder.INK_COLOR
    fig = plt.figure(figsize=(0.1, 0.1))
    fig.patch.set_alpha(0.0)
    fig.text(0.5, 0.5, f"${pdf_builder._to_mathtext(latex)}$", fontsize=pdf_builder._MATH_FONT_SIZE,
             ha="center", va="center", color=f"#{r:02x}{g:02x}{b:02x}")
    before = io.BytesIO()
    fig.savefig(before, format="png", dpi=pdf_builder._MATH_DPI, transparent=True, bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)

    path, w, h = pdf_builder._render_math_image(latex)
    assert path.read_bytes() == before.getvalue() and Image.open(path).size == (w, h)


@pytest.mark.skipif(sys.platform not in ("win32", "darwin"), reason="the app ships for Windows and Mac")
def test_the_fallback_font_is_found_on_this_system():
    """Without it Greek letters (σ, β) drop out of the PDF."""
    assert pdf_builder.FALLBACK_FONT_PATH.exists() and pdf_builder.FALLBACK_BOLD_PATH.exists()
