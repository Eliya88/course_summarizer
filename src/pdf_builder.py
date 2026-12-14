"""Renders a list of Markdown sections into one styled, right-to-left
Hebrew PDF with a handwritten look (Playpen Sans Hebrew).

Uses fpdf2 + uharfbuzz for real Hebrew text shaping and bidi reordering
(mixed Hebrew/English lines render correctly). Pure pip install, no GTK/
Pango system dependency, so it stays easy to set up on Windows.

This intentionally does NOT go through an HTML layer: fpdf2's write_html()
does not document reliable RTL support, so headings/paragraphs/bullets are
parsed directly from the Markdown and drawn with fpdf2 primitives, using
its built-in `markdown=True` cell option to bold `**text**` spans.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Tuple

import matplotlib
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.mathtext import MathTextParser
from fpdf import FPDF
from fpdf.enums import MethodReturnValue
from fpdf.image_parsing import SETTINGS as IMAGE_SETTINGS
from PIL import Image

from .paths import data_dir, resource
from .pdf_utils import embeddable_figure

# fpdf2 decodes every PNG figure and compresses it again on each build; zlib's
# default level 6 spends about half again the time of level 3 for ~15% smaller
# figures. Lossless either way, and only image streams use this setting.
IMAGE_SETTINGS.compression_level = 3

FONT_FAMILY = "PlaypenHebrew"
FONT_PATH = resource("assets/fonts/PlaypenSansHebrew.ttf")
FALLBACK_FAMILY = "Fallback"
# Arial, for the letters the main font lacks (Greek, some symbols): where each system keeps it.
if sys.platform == "darwin":
    FALLBACK_FONT_PATH = Path("/System/Library/Fonts/Supplemental/Arial.ttf")
    FALLBACK_BOLD_PATH = Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf")
else:
    FALLBACK_FONT_PATH = Path("C:/Windows/Fonts/arial.ttf")
    FALLBACK_BOLD_PATH = Path("C:/Windows/Fonts/arialbd.ttf")

INK_COLOR = (43, 38, 38)          # body text - warm near-black
HEADING_COLOR = (172, 74, 39)     # burnt-orange marker color for headings
RULE_COLOR = (222, 210, 195)      # faint notebook rule lines
CHAPTER_LABEL_COLOR = (166, 146, 132)  # muted warm gray for the running chapter header
PAGE_MARGIN = 20                  # left/right page margin, mm
PAGE_BG = (255, 253, 247)         # warm off-white "paper"
BACK_COVER_BG = (249, 238, 187)   # slightly yellow notebook-cover tone
BACK_COVER_RULE_COLOR = (214, 195, 140)  # rule lines a touch darker, to show against the yellow
HOME_LINK_TEXT = "לעמוד הראשון"  # the link to page 1 on a lecture's first page, when there is no course name


class NotebookPDF(FPDF):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.page_bg = PAGE_BG
        self.rule_color = RULE_COLOR
        self.page_dirty = False  # has anything been written on the current page yet?
        # Name of the chapter (unit) the current page belongs to, drawn small
        # at the top of every page. None on the covers, which have no chapter.
        self.chapter_label = None
        self.chapter_link = None  # link id of that chapter's first page
        self.chapter_start_page = None  # page number where that chapter starts
        self.home_link = None  # link id of the PDF's first page
        self.home_text = None  # that link's text: the course name
        self.page_offset = 0  # added to the printed page number (new chapters added to an existing PDF)

    def add_page(self, *args, **kwargs) -> None:
        super().add_page(*args, **kwargs)
        self.page_dirty = False

    def header(self) -> None:
        self.set_fill_color(*self.page_bg)
        self.rect(0, 0, self.w, self.h, style="F")
        # Faint horizontal ruled lines, like notebook paper.
        self.set_draw_color(*self.rule_color)
        self.set_line_width(0.2)
        y = 25
        while y < self.h - 15:
            self.line(12, y, self.w - 12, y)
            y += 8

        # Running chapter name, above the first ruled line. add_page() saves
        # and restores font/colors around this call, so changing them here
        # can't leak into the body text that follows.
        if self.chapter_label:
            self.set_font(FONT_FAMILY, size=8)
            self.set_text_color(*CHAPTER_LABEL_COLOR)
            # Only the label itself is clickable (back to the chapter's first
            # page), not the empty width to its left.
            # The page margin, not r_margin: a page that breaks inside an indented
            # bullet has a wider r_margin at this point.
            # A chapter's first page also gets a link back to the PDF's first
            # page on the left, so moving between chapters takes two clicks
            # from anywhere: the label above, then this. It reads as the course name.
            home = self.home_link is not None and self.page_no() == self.chapter_start_page
            room = self.w - 2 * PAGE_MARGIN
            if home:
                text = self.home_text or HOME_LINK_TEXT
                saved_shaping = self.text_shaping
                self.set_font(FONT_FAMILY, style="B", size=8)
                self.set_text_color(*HEADING_COLOR)
                _shaping(self, not _HEBREW_RE.search(text))  # "Deep Learning" would come out reversed as RTL
                home_width = min(self.get_string_width(text) + 2, room / 2)
                self.set_xy(PAGE_MARGIN, 13)
                self.cell(w=home_width, h=5, text=text, align="L", link=self.home_link)
                self.text_shaping = saved_shaping
                room -= home_width + 6
                self.set_font(FONT_FAMILY, size=8)
                self.set_text_color(*CHAPTER_LABEL_COLOR)
            width = min(self.get_string_width(self.chapter_label) + 2, room)
            self.set_xy(self.w - PAGE_MARGIN - width, 13)
            self.cell(w=width, h=5, text=self.chapter_label, align="R",
                      link=self.chapter_link if self.chapter_link is not None else "")
            self.set_draw_color(*self.rule_color)
            self.set_line_width(0.2)
            self.line(PAGE_MARGIN, 19.5, self.w - PAGE_MARGIN, 19.5)

        # Writing the label above moved the cursor; put it back where the
        # page's body content is expected to start. Without this, anything
        # drawn right after an automatic page break (a forced subject
        # heading, a wrapped paragraph) lands on top of the running header.
        self.set_xy(self.l_margin, self.t_margin)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(FONT_FAMILY, size=9)
        self.set_text_color(*RULE_COLOR)
        self.cell(0, 8, str(self.page_no() + self.page_offset), align="C")


_FONT_WEIGHTS = {"": 420, "B": 750}
_static_fonts: dict = {}  # weight -> its static font file, once made or found in this process


def _static_font_path(weight: int) -> Path:
    """Playpen Sans Hebrew is a variable font. Cutting one weight out of it
    (what add_font's `variations` does) takes seconds, on every build, so each
    weight is cut once and kept as a static font in the data folder. The file
    name has a hash of the source font and the fontTools version, so a new
    font or fontTools makes a new file."""
    if weight in _static_fonts and _static_fonts[weight].exists():
        return _static_fonts[weight]
    import fontTools
    from fontTools import ttLib
    from fontTools.varLib import instancer

    tag = hashlib.sha1(FONT_PATH.read_bytes() + fontTools.version.encode()).hexdigest()[:10]
    path = data_dir() / "cache" / "fonts" / f"{FONT_PATH.stem}-w{weight}-{tag}.ttf"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        # The same calls add_font makes, so the font comes out the same.
        font = ttLib.TTFont(str(FONT_PATH), recalcTimestamp=False, recalcBBoxes=False, lazy=True)
        instancer.instantiateVariableFont(font, {"wght": weight}, inplace=True, static=True)
        tmp = path.with_name(f"{path.stem}.{os.getpid()}.tmp")
        font.save(str(tmp))
        os.replace(tmp, path)  # whole or not at all, if two builds race
    _static_fonts[weight] = path
    return path


def _register_font(pdf: FPDF) -> None:
    for style, weight in _FONT_WEIGHTS.items():
        before = set(pdf.fonts)
        pdf.add_font(FONT_FAMILY, style=style, fname=str(_static_font_path(weight)))
        # Given `variations`, fpdf2 embeds the cut weight but shapes text with
        # HarfBuzz from the variable font file itself, at its default weight.
        # The layout has always come from that, so HarfBuzz keeps reading it.
        for key in set(pdf.fonts) - before:
            pdf.fonts[key].ttffile = FONT_PATH
    # Playpen has no Greek, so Greek words fall back to Arial where Windows has it.
    if FALLBACK_FONT_PATH.exists() and FALLBACK_BOLD_PATH.exists():
        pdf.add_font(FALLBACK_FAMILY, style="", fname=str(FALLBACK_FONT_PATH))
        pdf.add_font(FALLBACK_FAMILY, style="B", fname=str(FALLBACK_BOLD_PATH))
        pdf.set_fallback_fonts([FALLBACK_FAMILY])


_BOLD_TOKEN_RE = re.compile(r"(\*\*.+?\*\*)", re.S)


def _split_bold_runs(text: str):
    """Splits into (is_bold, content) runs. A leading colon on a regular
    run right after a bold run is merged into the bold run (see
    _write_richtext for why)."""
    tokens = [t for t in _BOLD_TOKEN_RE.split(text) if t]
    runs = []
    for tok in tokens:
        m = re.match(r"^\*\*(.+)\*\*$", tok, re.S)
        runs.append((True, m.group(1)) if m else (False, tok))

    for i in range(len(runs) - 1):
        is_bold, content = runs[i]
        nxt_bold, nxt_content = runs[i + 1]
        if is_bold and not nxt_bold and nxt_content.startswith(":"):
            runs[i] = (True, content + ":")
            runs[i + 1] = (False, nxt_content[1:])
    return runs


_HEBREW_RE = re.compile(r"[֐-׿]")
_LATIN_TAIL_RE = re.compile(r"[A-Za-z][^֐-׿]*$")


def _tokenize_words(text: str, prefix: str = "", numbered: bool = False):
    """Splits into a flat list of (word, is_bold) tokens in logical
    (reading) order, from **bold**-marked runs.

    Placing words right-to-left one at a time is only correct for Hebrew,
    where each word really is its own RTL unit. Doing that to a run of
    consecutive non-Hebrew words (an English term, or a whole embedded
    phrase like "(Out of Vocabulary - OOV)") reverses their order relative
    to each other. So contiguous non-Hebrew words within a run are grouped
    into one atomic chunk instead of being split individually - a single
    call/unit lets the shaping engine keep its internal left-to-right
    order intact. Hebrew words are still split individually, since that's
    what allows the line to wrap at the right spots.

    `numbered` says the text starts with a topic number, which may be a
    sub-topic's "3.2" ("1.5 GPUs" in a sentence is not one)."""
    number_re = r"\d+(?:\.\d+)*[.)]?" if numbered else r"\d+[.)]"
    # The bullet is its own token, so it stays at the right edge even when
    # the line starts with an English or math run.
    tokens = [(prefix.strip(), False)] if prefix.strip() else []
    runs = _split_bold_runs(text) or [(False, "")]
    for is_bold, content in runs:
        words = content.split()
        i = 0
        while i < len(words):
            # A non-Hebrew word starts a run of the non-Hebrew words after it.
            # So does a Hebrew prefix glued to English ("ו-Language Models");
            # split apart, they would be placed right-to-left and swap places.
            # A leading "3." (or a topic's "3.2") is its own token too, so it stays
            # at the right edge even when the title goes on in English.
            j = i + 1
            is_number = not tokens and re.fullmatch(number_re, words[i])
            if not is_number and (not _HEBREW_RE.search(words[i]) or _LATIN_TAIL_RE.search(words[i])):
                while j < len(words) and not _HEBREW_RE.search(words[j]):
                    j += 1
            tokens.append((" ".join(words[i:j]), is_bold))
            i = j
    return tokens


# The model writes inline LaTeX in sentences ("$1/T$", or a bare
# "\log \sigma(f(n_i) \cdot f(u))" naming a formula's term). The "$"s are
# dropped here; a math-looking run is then typeset inline (_inline_math), and
# any other LaTeX is turned into plain characters (_plain_math). Quotes and
# backticks rule out "$1 billion".
_INLINE_MATH_RE = re.compile(r"\${1,2}(?!\s)([^$\n'\"`]+?)(?<!\s)\${1,2}")
# A LaTeX command, a braced sub/superscript, or a one-letter "n_i" / "e^x".
_MATH_MARK_RE = re.compile(r"\\[A-Za-z]|[_^]\{|(?<![A-Za-z0-9])[A-Za-z][_^][A-Za-z0-9]")
_TEX_TEXT_ARG_RE = re.compile(r"\\(?:text|mathrm|mathbf|mathit|mathcal|operatorname)\{[^{}]*\}")
_INLINE_MATH_SIZE = 1.0  # mathtext size relative to the body text's point size
_TEX_WORDS = {
    **dict(zip("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi pi rho sigma tau "
               "phi chi psi omega Gamma Delta Theta Lambda Pi Sigma Phi Omega".split(), "αβγδεζηθικλμνξπρστφχψωΓΔΘΛΠΣΦΩ")),
    "ldots": "…", "cdots": "…", "dots": "…", "mid": "|", "cdot": "·", "times": "×", "infty": "∞",
    "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠", "approx": "≈", "sum": "∑",
    "prod": "∏", "sqrt": "√", "to": "→", "rightarrow": "→", "in": " in ",  # no ∈ in either font
    "left": "", "right": "", ",": " ", ";": " ", "!": "", "quad": " ",
}


def _plain_math(body: str) -> str:
    """Inline LaTeX as plain text: "\\frac{a}{b}" -> "a/b", "x_{t-1}" -> "x_(t-1)", "\\lambda" -> "λ"."""
    body = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}",
                  lambda m: "/".join(p if len(p) == 1 else f"({p})" for p in m.groups()), body)
    body = re.sub(r"\\(?:mathrm|text|mathbf|mathit|mathcal|operatorname)\{([^{}]*)\}", r"\1", body)
    body = re.sub(r"\\([A-Za-z]+|[,;!])", lambda m: _TEX_WORDS.get(m[1], m[1]), body)
    body = re.sub(r"([_^])\{([^{}]*)\}", lambda m: m[1] + (m[2] if len(m[2]) == 1 else f"({m[2]})"), body)
    return re.sub(r"\s+", " ", body.replace("{", "").replace("}", "")).strip()


def _split_inline_math(token: str, bold: bool = False) -> Optional[Tuple[str, str, str]]:
    """(leading punctuation, LaTeX body, trailing punctuation) if a non-Hebrew
    token is a math expression to typeset, else None. A token with English
    words in it ("the loss \\mathcal{L}") stays text: mathtext would set the
    words in italic math letters. A bold symbol with no LaTeX in it ("**f(u)**:",
    "**k**:", the term a formula's explanation bullet opens with) is
    typeset too, so it matches the terms that are written in LaTeX."""
    m = re.fullmatch(r"([:;,]*)(.*?)([.,:;!?]*)", token, re.S)
    lead, body, trail = m.groups()
    bare_symbol = (bold and re.fullmatch(r"[A-Za-z0-9()\[\]+\-*/=<>|,' ]+", body)
                   and re.search(r"[A-Za-z]", body) and not re.search(r"[A-Za-z]{2,}", body))
    if not (bare_symbol or _MATH_MARK_RE.search(body)) or "://" in body:
        return None
    letters = re.sub(r"\\[A-Za-z]+", "", _TEX_TEXT_ARG_RE.sub("", body))
    if re.search(r"[A-Za-z]{3,}", letters):
        return None
    return lead, body, trail


_inline_math_cache: dict = {}


# mathtext's \boldsymbol only thickens the symbols directly inside it: a
# subscript, a fraction's parts or a sum's limits stay thin. So a bold term
# wraps each symbol on its own: "f(n_i)" -> "\boldsymbol{f(n}_\boldsymbol{i}\boldsymbol{)}".
_BOLD_MATH_TOKEN_RE = re.compile(
    r"(?P<keep>\\(?:mathbb|mathcal|mathrm|text|operatorname|mathbf|mathit)\{[^{}]*\}"  # a styled group as is
    r"|\\(?:left|right|big|Big|bigg|Bigg)[lr]?\\?[^A-Za-z\s]?)"                       # a sized delimiter as is
    r"|(?P<op>\\(?:log|ln|exp|max|min|arg|sin|cos|tan|tanh|softmax)(?![A-Za-z]))"     # an operator name
    r"|(?P<cmd>\\[A-Za-z]+)"
    r"|(?<=[_^])(?P<script>[A-Za-z0-9])"  # an unbraced sub/superscript is one character
    r"|(?P<sym>(?:[A-Za-z0-9()\[\],.|/'!]|(?:^|(?<=[(\[,]))-)+)")  # a "-" after "(" is a sign
# Commands that are symbols, so \boldsymbol takes them; the rest (\frac, \sum,
# \sqrt, \hat...) shape what follows and are left alone. So are operators and
# relations (+, =, \cdot, \sim...): inside \boldsymbol they lose their spacing.
_BOLD_SYMBOL_CMDS = set("alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda "
                        "mu nu xi pi rho sigma tau upsilon phi varphi chi psi omega Gamma Delta Theta Lambda Xi "
                        "Pi Sigma Phi Psi Omega infty partial nabla ell".split())
_UNDERLINE_GAP, _UNDERLINE_PX = 6, 4  # px at _MATH_DPI, under a bold term


def _bold_mathtext(tex: str) -> str:
    """tex with every symbol in it set bold, subscripts and fractions included."""
    def bold(m: re.Match) -> str:
        if m["op"]:  # \mathbf drops the operator's space after it, so it's put back
            return r"\mathbf{" + m["op"][1:] + r"}\,"
        if m["cmd"]:
            return r"\boldsymbol{" + m["cmd"] + "}" if m["cmd"][1:] in _BOLD_SYMBOL_CMDS else m["cmd"]
        if m["script"] or m["sym"]:
            return r"\boldsymbol{" + m[0] + "}"
        return m[0]
    return _BOLD_MATH_TOKEN_RE.sub(bold, tex)


# One parser for the whole run: it remembers what it parsed, and making one
# per expression threw that away.
_MATH_PARSER = MathTextParser("agg")
# Bump when the rendering below changes, so the disk cache (see _math_cache_get)
# stops serving images drawn the old way.
_MATH_RENDER_VERSION = 2
_MATH_FAILED = "failed"
_math_index: Optional[dict] = None  # cache key -> (path, px width, px height, depth px), or _MATH_FAILED


@lru_cache(maxsize=None)
def _font_prop(size_pt: float) -> FontProperties:
    return FontProperties(size=size_pt)


def _parse_math(tex: str, size_pt: float):
    return _MATH_PARSER.parse(f"${tex}$", dpi=_MATH_DPI, prop=_font_prop(size_pt))


def _math_dir() -> Path:
    return data_dir() / "cache" / "math"


def _math_key(*parts) -> str:
    """A cache key for a math image: everything its pixels depend on."""
    raw = repr((parts, _MATH_DPI, matplotlib.__version__, _MATH_RENDER_VERSION))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]


def _math_cache_get(key: str):
    """(path, px width, px height, depth px) of a cached math image,
    _MATH_FAILED if it didn't parse last time, None if it isn't cached.
    Files are named <key>_<w>x<h>x<depth>.png (or <key>_failed), so one look
    at the folder lists them all."""
    global _math_index
    if _math_index is None:
        _math_index = {}
        try:
            entries = list(os.scandir(_math_dir()))
        except OSError:
            entries = []
        for entry in entries:
            k, _, rest = entry.name.partition("_")
            if rest == _MATH_FAILED:
                _math_index[k] = _MATH_FAILED
            elif rest.endswith(".png"):
                try:
                    w, h, depth = rest[:-4].split("x")
                    _math_index[k] = (Path(entry.path), int(w), int(h), float(depth))
                except ValueError:
                    continue
    hit = _math_index.get(key)
    if hit is not None and hit != _MATH_FAILED and not hit[0].exists():
        del _math_index[key]  # the cache folder was cleared since
        return None
    return hit


def _math_cache_put(key: str, rgba: Optional[np.ndarray] = None, depth: float = 0.0, png: Optional[bytes] = None):
    """Saves a rendered math image, given as pixels or as PNG bytes (or, with
    neither, that it didn't parse) and returns what _math_cache_get returns
    for it from now on."""
    _math_cache_get(key)  # loads the index
    folder = _math_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if rgba is None and png is None:
        (folder / f"{key}_{_MATH_FAILED}").touch()
        _math_index[key] = _MATH_FAILED
        return _MATH_FAILED
    if png is not None:
        w, h = Image.open(io.BytesIO(png)).size
    else:
        h, w = rgba.shape[:2]
    path = folder / f"{key}_{w}x{h}x{depth!r}.png"
    tmp = path.with_name(f"{key}.{os.getpid()}.tmp")
    if png is not None:
        tmp.write_bytes(png)
    else:
        Image.fromarray(rgba, "RGBA").save(tmp, format="PNG")
    os.replace(tmp, path)  # whole or not at all, if two builds race
    _math_index[key] = (path, w, h, depth)
    return _math_index[key]


def _colored(alpha: np.ndarray, color: Tuple[int, int, int]) -> np.ndarray:
    rgba = np.zeros((*alpha.shape, 4), dtype=np.uint8)
    rgba[..., :3] = color
    rgba[..., 3] = alpha
    return rgba


def _render_inline_math(body: str, size: float, color: Tuple[int, int, int] = INK_COLOR,
                        bold: bool = False, underline: bool = False) -> Optional[Tuple[Path, float, float, float]]:
    """A short LaTeX expression typeset at the body text's size, as
    (png path, width mm, height mm, depth mm below the baseline), or None if
    mathtext can't parse it. A bold one (the term a formula's explanation
    bullet opens with) is set in bold, and underlined too when `underline`,
    so it reads as the term. Kept on disk across runs (see _math_cache_get)."""
    key = (body, size, color, bold, underline)
    if key not in _inline_math_cache:
        result = None
        try:
            tex = _to_mathtext(body)
            bold_tex = _bold_mathtext(tex) if bold else ""
            size_pt = size * _INLINE_MATH_SIZE
            disk_key = _math_key("inline", tex, bold_tex, size_pt, color, underline)
            cached = _math_cache_get(disk_key)
            if cached is None:
                parsed = None
                if bold:
                    try:
                        parsed = _parse_math(bold_tex, size_pt)
                    except Exception:
                        pass  # not everything takes \boldsymbol; thin (and underlined) is still the term
                try:
                    parsed = parsed or _parse_math(tex, size_pt)
                except Exception:
                    _math_cache_put(disk_key)
                    raise
                alpha = np.asarray(parsed.image, dtype=np.uint8)
                depth = parsed.depth
                if underline:
                    line = np.zeros((_UNDERLINE_GAP + _UNDERLINE_PX, alpha.shape[1]), dtype=np.uint8)
                    line[_UNDERLINE_GAP:] = 255
                    alpha = np.vstack([alpha, line])
                    depth += _UNDERLINE_GAP + _UNDERLINE_PX
                cached = _math_cache_put(disk_key, _colored(alpha, color), depth)
            if cached != _MATH_FAILED:
                path, w, h, depth = cached
                mm = 25.4 / _MATH_DPI
                result = (path, w * mm, h * mm, depth * mm)
        except Exception:
            result = None
        _inline_math_cache[key] = result
    return _inline_math_cache[key]


# Drawn in an RTL paragraph, the symbols in a Latin/math run attach to the
# right-to-left side: "T → ∞" shows as "∞ → T" and "1/T" as "T/1". So each
# such run is drawn as its own left-to-right cell. (Left-to-right marks would
# do it in one cell, but they come from the Arial fallback, and fpdf then
# garbles the glyphs of the line.) A Hebrew prefix ("ב-") and sentence
# punctuation at the end stay in the right-to-left pieces.
_LTR_RUN_RE = re.compile(r"([^\s֐-׿\-־][^֐-׿]*?)(?=[.,:;!?]*\s*(?:[֐-׿]|$))")


@lru_cache(maxsize=16384)
def _bidi_pieces(word: str) -> List[Tuple[str, bool]]:
    """(text, is_ltr) pieces of a word in reading order. Cached, so don't change the list."""
    parts = _LTR_RUN_RE.split(word)
    return [(p, i % 2 == 1 and bool(re.search(r"[A-Za-z0-9]", p))) for i, p in enumerate(parts) if p]


_SHAPING = {True: ("ltr", "latn", "en"), False: ("rtl", "hebr", "he")}


def _shaping(pdf: FPDF, ltr: bool) -> None:
    direction, script, language = _SHAPING[ltr]
    current = pdf.text_shaping
    if current and current["script"] == script and current["language"] == language and not current["features"]:
        return  # already set: words switch back and forth, tens of thousands of times a build
    pdf.set_text_shaping(use_shaping_engine=True, direction=direction, script=script, language=language)


def _text_width(pdf: FPDF, text: str, bold: bool, size: float) -> float:
    """get_string_width in the body font, remembered per document: a build
    measures the same words over and over, and each measure runs the shaper.
    The width depends on the shaping in effect, so that is part of the key."""
    pdf.set_font(FONT_FAMILY, style="B" if bold else "", size=size)
    shaping = pdf.text_shaping
    key = (text, bold, size, shaping and shaping["script"])
    memo = pdf.__dict__.setdefault("_width_memo", {})
    width = memo.get(key)
    if width is None:
        width = memo[key] = pdf.get_string_width(text)
    return width


def _write_richtext(pdf: FPDF, text: str, size: float, prefix: str = "",
                    link: Optional[int] = None, numbered: bool = False, underline_terms: bool = True) -> None:
    """Renders one right-aligned RTL paragraph with correct bold/regular
    styling and correct word-wrapping, laying out words manually instead
    of going through fpdf2's multi_cell/write.

    Two separate fpdf2 bugs forced this: (1) multi_cell's markdown=True
    bold parsing runs independently on each bidi-reordered fragment, so a
    "**" marker that lands in its own neutral bidi fragment (which happens
    whenever a bold run sits right at an English/Hebrew script boundary,
    e.g. "**Smoothing**: ...טכניקה") gets detached from the word it should
    wrap, misapplying bold to the wrong stretch of text. (2) write(), which
    sidesteps that by using single-styled calls, does not right-align
    wrapped lines at all - every wrapped line starts flush at the left
    margin, breaking RTL paragraphs that span more than one line.
    Manually measuring word widths, greedily wrapping them into lines, and
    placing each word's cell() explicitly from the right margin leftward
    avoids both bugs at once.

    `link`, when given, is an fpdf2 internal-link id: every laid-out line
    gets a clickable rectangle covering exactly the text it drew.
    """
    h = size * 0.6
    text = _INLINE_MATH_RE.sub(lambda m: m[1], text)

    def word_width(word: str, bold: bool) -> float:
        return _text_width(pdf, word, bold, size)

    right_edge = pdf.w - pdf.r_margin
    max_w = right_edge - pdf.l_margin

    def fit_pieces(chunk: str, bold: bool) -> List[str]:
        """A non-Hebrew chunk wider than a whole line (a long English
        quote) is cut at spaces into pieces that each fit, so it wraps
        instead of running off the page."""
        pieces, cur = [], ""
        for w in chunk.split(" "):
            cand = f"{cur} {w}" if cur else w
            if cur and word_width(cand, bold) > max_w:
                pieces.append(cur)
                cur = w
            else:
                cur = cand
        return pieces + [cur]

    # A math token is (word, bold, (lead, png, img_w, img_h, depth, trail)):
    # the expression typeset as an image, with any sentence punctuation
    # around it drawn as text on either side.
    words = []
    for w, b in _tokenize_words(text, prefix=prefix, numbered=numbered):
        split = None if _HEBREW_RE.search(w) else _split_inline_math(w, b)
        img = split and _render_inline_math(split[1], size, tuple(int(c) for c in pdf.text_color.colors255),
                                               b, b and underline_terms)
        if img:
            words.append((w, b, (split[0], *img, split[2])))
            continue
        if "\\" in w or re.search(r"[_^]\{", w):
            w = _plain_math(w)
        # ponytail: a single space-less word wider than the line (a long URL) still overflows.
        words += [(piece, b, None) for piece in (fit_pieces(w, b) if word_width(w, b) > max_w else [w])]
    space_w = word_width(" ", False)

    def token_width(word: str, bold: bool, math) -> float:
        if math is None:
            return word_width(word, bold)
        lead, _, img_w, _, _, trail = math
        return word_width(lead, bold) + img_w + word_width(trail, bold)

    lines, cur_line, cur_w = [], [], 0.0
    for word, is_bold, math in words:
        ww = token_width(word, is_bold, math)
        extra = ww if not cur_line else space_w + ww
        if cur_line and cur_w + extra > max_w:
            lines.append(cur_line)
            cur_line, cur_w = [], 0.0
            extra = ww
        cur_line.append((word, is_bold, ww, math))
        cur_w += extra
    if cur_line:
        lines.append(cur_line)

    # fpdf2 sets a cell's baseline 0.3 em below its vertical middle. A math
    # image sits on that baseline, and a tall one (a fraction, a sum with
    # limits) grows its line so it doesn't run into the lines around it.
    baseline = h / 2 + 0.3 * size * 25.4 / 72

    for line in lines:
        above = max([m[3] - m[4] - baseline for *_, m in line if m] + [0.0])
        below = max([m[4] - (h - baseline) for *_, m in line if m] + [0.0])
        y = pdf.get_y()
        if y + above + h + below > pdf.page_break_trigger:
            pdf.add_page()
            y = pdf.get_y()
        y += above
        x = right_edge
        for word, is_bold, ww, math in line:
            x -= ww
            if math is not None:
                lead, png, img_w, img_h, depth, trail = math
                pdf.set_font(FONT_FAMILY, style="B" if is_bold else "", size=size)
                _shaping(pdf, True)
                trail_w = word_width(trail, is_bold)
                if trail:
                    pdf.set_xy(x, y)
                    pdf.cell(w=trail_w, h=h, text=trail)
                # Text is drawn c_margin into its cell; the image is moved the same way.
                pdf.image(str(png), x=x + trail_w + pdf.c_margin, y=y + baseline - (img_h - depth), w=img_w, h=img_h)
                if lead:
                    pdf.set_xy(x + trail_w + img_w, y)
                    pdf.cell(w=word_width(lead, is_bold), h=h, text=lead)
            else:
                px = x + ww
                for piece, ltr in _bidi_pieces(word):
                    pw = word_width(piece, is_bold)
                    px -= pw
                    pdf.set_xy(px, y)
                    _shaping(pdf, ltr)
                    pdf.cell(w=pw, h=h, text=piece)
            _shaping(pdf, False)
            x -= space_w
        if link is not None:
            # x sits one space to the left of the last word drawn, so the
            # text actually spans [x + space_w, right_edge].
            line_left = x + space_w
            pdf.link(line_left, y, right_edge - line_left, h, link)
        pdf.set_xy(pdf.l_margin, y + h + below)


_MATH_FONT_SIZE = 15  # pt - the visual scale rendered formulas come out at
_MATH_DPI = 300        # raster quality only; physical size is derived from this

_MATRIX_BRACKETS = {"b": (r"\left[", r"\right]"), "p": (r"\left(", r"\right)"), "v": (r"\left|", r"\right|"),
                    "V": (r"\left\Vert", r"\right\Vert"), "": ("", "")}

# Common LaTeX the model writes that mathtext doesn't know, rewritten to an
# equivalent it does. \big( etc. only size a delimiter, so dropping the
# command keeps the delimiter itself.
_MATHTEXT_FIXES = [
    (re.compile(r"\\[Bb]igg?[lr]?(?![a-zA-Z])"), ""),
    (re.compile(r"\\#"), r"{\\#}"),  # a bare \# doesn't parse, a braced one does
    (re.compile(r"\\iff(?![a-zA-Z])"), r"\\Leftrightarrow"),
    (re.compile(r"\\implies(?![a-zA-Z])"), r"\\Rightarrow"),
    (re.compile(r"\\x(right|left)arrow\{((?:[^{}]|\{[^{}]*\})*)\}"), r"\\overset{\2}{\\long\1arrow}"),
    # No matrix environments either: stack the rows with \substack, columns a \quad apart.
    (re.compile(r"\\begin\{([bpvV]?)matrix\}(.*?)\\end\{\1matrix\}", re.S),
     lambda m: _MATRIX_BRACKETS[m[1]][0] + r"\,\substack{" + m[2].replace("&", r"\quad ") + r"}\,"
     + _MATRIX_BRACKETS[m[1]][1]),
]


def _to_mathtext(latex_body: str) -> str:
    for pattern, repl in _MATHTEXT_FIXES:
        latex_body = pattern.sub(repl, latex_body)
    return latex_body


def _split_cases(latex_body: str) -> List[str]:
    """mathtext has no \\begin{cases}, so "f = \\begin{cases} a & c_1 \\\\ b & c_2 \\end{cases}"
    becomes one formula per case: "f = a \\quad c_1" and "f = b \\quad c_2"."""
    m = re.search(r"\\begin\{cases\}(.*?)\\end\{cases\}", latex_body, re.S)
    if not m:
        return [latex_body]
    head, tail = latex_body[:m.start()], latex_body[m.end():]
    rows = []
    for row in filter(str.strip, re.split(r"\\\\", m[1])):
        value, _, cond = row.partition("&")
        rows.append(head + value.strip() + (rf" \quad {cond.strip()}" if cond.strip() else "") + tail)
    return rows


def _draw_formula_png(tex: str) -> bytes:
    """A standalone formula drawn as it always was (a figure saved with a
    tight box), so its size, and with it the page layout, stays the same.
    A bare Figure, not pyplot: same pixels, nothing global to close."""
    r, g, b = INK_COLOR
    fig = Figure(figsize=(0.1, 0.1))
    FigureCanvasAgg(fig)
    fig.patch.set_alpha(0.0)
    fig.text(0.5, 0.5, f"${tex}$", fontsize=_MATH_FONT_SIZE, ha="center", va="center",
             color=f"#{r:02x}{g:02x}{b:02x}")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=_MATH_DPI, transparent=True, bbox_inches="tight", pad_inches=0.08)
    return buf.getvalue()


def _render_math_image(latex_body: str) -> Optional[Tuple[Path, int, int]]:
    """Renders a LaTeX math expression via matplotlib's "mathtext" parser -
    a real subset of LaTeX math syntax (\\frac, \\sum, \\sqrt, sub/superscripts,
    Greek letters, \\left(...\\right), etc.) that needs no system LaTeX
    install - to a transparent PNG, as (path, px width, px height). Kept on
    disk across runs (see _math_cache_get). Returns None if the
    expression fails to parse, so the caller can fall back to plain text
    instead of crashing the whole build over one malformed formula."""
    try:
        tex = _to_mathtext(latex_body)
        key = _math_key("formula", tex, _MATH_FONT_SIZE, INK_COLOR)
        cached = _math_cache_get(key)
        if cached is None:
            try:
                png = _draw_formula_png(tex)
            except Exception:
                _math_cache_put(key)
                raise
            cached = _math_cache_put(key, png=png)
        if cached == _MATH_FAILED:
            return None
        path, w, h, _ = cached
        return path, w, h
    except Exception:
        return None


def _write_formula_text_fallback(pdf: FPDF, text: str, size: float = 12.0) -> None:
    """Old plain-text-in-a-box rendering, used only if a formula doesn't
    parse as mathtext (e.g. the model slipped back into plain notation
    instead of LaTeX). Standalone formulas are pure LTR content; rendering
    them under the document's global RTL paragraph direction is what caused
    garbled ordering (e.g. a leading Hebrew-adjacent period jumping to the
    front), so shaping is switched to LTR just for this one line."""
    pdf.set_font(FONT_FAMILY, size=size)
    _shaping(pdf, True)

    h = size * 0.6
    pad_x, pad_y = 6.0, 3.0
    box_w = min(pdf.epw, pdf.get_string_width(text) + 2 * pad_x + 4)
    box_x = pdf.l_margin + (pdf.epw - box_w) / 2

    height_used = pdf.multi_cell(
        w=box_w - 2 * pad_x, h=h, text=text, markdown=True, align="C",
        dry_run=True, output=MethodReturnValue.HEIGHT,
    )
    if pdf.get_y() + height_used + 2 * pad_y > pdf.page_break_trigger:
        pdf.add_page()
    box_y = pdf.get_y()

    pdf.set_draw_color(*HEADING_COLOR)
    pdf.set_line_width(0.4)
    pdf.rect(box_x, box_y, box_w, height_used + 2 * pad_y)

    pdf.set_xy(box_x + pad_x, box_y + pad_y)
    pdf.set_text_color(*INK_COLOR)
    pdf.multi_cell(w=box_w - 2 * pad_x, h=h, text=text, markdown=True, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(box_y + height_used + 2 * pad_y)

    _shaping(pdf, False)


def _write_formula(pdf: FPDF, text: str, top_gap: float = 4.0) -> None:
    """Draws a standalone formula as real typeset math (rendered via
    matplotlib's mathtext, see _render_math_image), boxed like a callout
    equation in a textbook. Falls back to the old plain-text box if the
    text doesn't parse as math."""
    cases = _split_cases(text)
    if len(cases) > 1:
        for i, row in enumerate(cases):
            _write_formula(pdf, row, top_gap if i == 0 else 1.0)
        return
    pdf.ln(top_gap)

    rendered = _render_math_image(text)
    if rendered is None:
        _write_formula_text_fallback(pdf, text)
        pdf.page_dirty = True
        return

    img_path, px_w, px_h = rendered
    img_w_mm = px_w / _MATH_DPI * 25.4
    img_h_mm = px_h / _MATH_DPI * 25.4

    max_w = pdf.epw * 0.85
    if img_w_mm > max_w:
        scale = max_w / img_w_mm
        img_w_mm *= scale
        img_h_mm *= scale

    pad_x, pad_y = 6.0, 4.0
    box_w = img_w_mm + 2 * pad_x
    box_h = img_h_mm + 2 * pad_y
    box_x = pdf.l_margin + (pdf.epw - box_w) / 2

    if pdf.get_y() + box_h > pdf.page_break_trigger:
        pdf.add_page()
    box_y = pdf.get_y()

    pdf.set_draw_color(*HEADING_COLOR)
    pdf.set_line_width(0.4)
    pdf.rect(box_x, box_y, box_w, box_h)

    pdf.image(str(img_path), x=box_x + pad_x, y=box_y + pad_y, w=img_w_mm, h=img_h_mm)
    pdf.set_y(box_y + box_h)
    pdf.page_dirty = True


def _write_image(pdf: FPDF, path: str, top_gap: float = 4.0) -> None:
    """Draws a slide figure centered, at most 80% of the text width and never
    taller than a page. Skipped silently if the image file is gone (e.g. the
    cache folder was deleted) or can't be decoded."""
    try:
        path = str(embeddable_figure(Path(path)))
        with Image.open(path) as img:
            px_w, px_h = img.size
    except Exception:
        return

    w = pdf.epw * 0.8
    h = w * px_h / px_w
    max_h = pdf.page_break_trigger - pdf.t_margin - top_gap
    if h > max_h:
        w, h = w * max_h / h, max_h

    pdf.ln(top_gap)
    if pdf.get_y() + h > pdf.page_break_trigger:
        pdf.add_page()
    y = pdf.get_y()
    pdf.image(path, x=pdf.l_margin + (pdf.epw - w) / 2, y=y, w=w, h=h)
    pdf.set_y(y + h)
    pdf.page_dirty = True


def _write_paragraph(pdf: FPDF, text: str, size: float = 11.5, top_gap: float = 2.0) -> None:
    pdf.set_text_color(*INK_COLOR)
    pdf.ln(top_gap)
    _write_richtext(pdf, text, size=size)
    pdf.page_dirty = True


def _write_toc_item(pdf: FPDF, number, title: str, link: Optional[int],
                    size: float = 12.0, top_gap: float = 2.6) -> None:
    """One clickable table-of-contents line on the cover page. Drawn in the
    heading color so it reads as a link, and jumping to `link`'s chapter.
    A sub-topic number ("3.2") is indented and smaller under its topic."""
    sub = "." in str(number)
    indent = 14 if sub else 6
    pdf.set_text_color(*HEADING_COLOR)
    pdf.ln(1.2 if sub else top_gap)
    pdf.set_right_margin(pdf.r_margin + indent)
    _write_richtext(pdf, f"{number} {title}" if sub else f"{number}. {title}",
                    size=size - 1.5 if sub else size, link=link, numbered=True)
    pdf.set_right_margin(pdf.r_margin - indent)
    pdf.set_text_color(*INK_COLOR)
    pdf.page_dirty = True


def _write_list_item(pdf: FPDF, text: str, size: float = 11.5, top_gap: float = 2.2) -> None:
    pdf.set_text_color(*INK_COLOR)
    pdf.ln(top_gap)
    # Bullet goes FIRST in the logical string: with RTL paragraph direction
    # the first logical character renders at the visual right (start) side,
    # which is where a bullet belongs for right-aligned Hebrew text.
    pdf.set_right_margin(pdf.r_margin + 6)
    _write_richtext(pdf, text, size=size, prefix="• ")
    pdf.set_right_margin(pdf.r_margin - 6)
    pdf.page_dirty = True


# Headings at these levels mark the start of a new "subject" - each one
# starts on a fresh page (unless it's the very first thing on an
# already-blank page, to avoid a pointless blank page before it).
# The glossary and the past-exam question both close out a unit, and each
# gets its own page like any other subject.
_SUBJECT_HEADING_TEXT = {"מושגי מפתח", "שאלה ממבחנים קודמים"}


# A sub-topic (or a heading inside one) that would start this far down the
# page moves to the next page instead, so a heading is never left at the
# bottom with its content overleaf. Fractions of the writable height.
_LATE_HEADING_START = {4: 0.75, 5: 0.85}


def _page_fill(pdf: FPDF) -> float:
    """How much of the current page's writable height is used, 0..1."""
    return (pdf.get_y() - pdf.t_margin) / (pdf.page_break_trigger - pdf.t_margin)


def _write_heading(pdf: FPDF, text: str, level: int) -> float:
    """Draws the heading and returns the y it starts at (after any page break)."""
    is_subject_heading = level == 3 or text.strip() in _SUBJECT_HEADING_TEXT
    if is_subject_heading and pdf.page_dirty:
        pdf.add_page()
    elif level in _LATE_HEADING_START and pdf.page_dirty and _page_fill(pdf) > _LATE_HEADING_START[level]:
        pdf.add_page()
        is_subject_heading = True  # starts its page the same way: no gap above
    top = pdf.get_y()

    # 3 = topic, 4 = sub-topic, 5 = a heading inside one.
    sizes = {1: 24, 2: 17, 3: 14.5, 4: 13, 5: 12}
    gaps = {1: 4, 2: 8, 3: 6, 4: 7, 5: 4}
    pdf.ln(0 if is_subject_heading and not pdf.page_dirty else gaps[level])
    pdf.set_font(FONT_FAMILY, style="B", size=sizes[level])
    pdf.set_text_color(*HEADING_COLOR)
    if level == 1:
        pdf.multi_cell(w=pdf.epw, h=sizes[level] * 0.7, text=text, align="C", new_x="LMARGIN", new_y="NEXT")
    else:  # multi_cell puts the "3." of "3. ImageNet ורשתות" left of ImageNet
        _write_richtext(pdf, f"**{text.replace('**', '')}**", size=sizes[level], underline_terms=False,
                        numbered=bool(_NUMBERED_RE.match(text)))
    if level <= 2:
        pdf.set_draw_color(*HEADING_COLOR)
        pdf.set_line_width(0.5)
        y = pdf.get_y() + 1
        pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
        pdf.ln(3)
    pdf.page_dirty = True
    return top


_LIST_RE = re.compile(r"^\s*(?:[-*]|\d+[\.\)])\s+(.*)$")
_HEADING_RE = re.compile(r"^(#{1,6})(?:\s+(.*))?$")
_FORMULA_RE = re.compile(r"^@@F@@\s*(.*)$")
# Slide figure, already resolved to a local file by the pipeline: "@@IMG@@ C:\...\deck_p7.jpg".
_IMG_RE = re.compile(r"^@@IMG@@\s*(.+)$")
# Cover-page table-of-contents entry: "@@TOC@@ 3|Corpus Linguistics".
_TOC_RE = re.compile(r"^@@TOC@@\s*(\d+)\|(.*)$")
# A chapter's numbered topic list ("3. title" or sub-topic "3.2 title" under
# "## נושאים:") and the "### 3. title" / "#### 3.2 title" heading each item jumps to.
_NUMBERED_RE = re.compile(r"^(\d+[\.\)]|\d+\.\d+\.?)\s+(.*)$")
_TOPICS_HEADING = "נושאים"


def _render_section(pdf: FPDF, section_md: str,
                    chapter_links: Optional[List[int]] = None) -> None:
    # Topic links are seeded at page 1 and retargeted when their heading is
    # drawn, the same way chapter links are (see build_pdf).
    topic_links, in_topics = {}, False
    for raw_line in section_md.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue

        toc_match = _TOC_RE.match(line.strip())
        if toc_match:
            number = int(toc_match.group(1))
            link = None
            if chapter_links and 1 <= number <= len(chapter_links):
                link = chapter_links[number - 1]
            _write_toc_item(pdf, number, toc_match.group(2).strip(), link)
            continue

        formula_match = _FORMULA_RE.match(line.strip())
        if formula_match:
            _write_formula(pdf, formula_match.group(1).strip())
            continue

        img_match = _IMG_RE.match(line.strip())
        if img_match:
            # Summaries cached before the pipeline's marker fix can hold two
            # figures glued onto one line ("...p10.jpg@@IMG@@ ...p11.jpg").
            for path in img_match.group(1).split("@@IMG@@"):
                if path.strip():
                    _write_image(pdf, path.strip())
            continue

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            # An empty "### " the model sometimes leaves behind would draw a blank subject page.
            title = (heading_match.group(2) or "").strip()
            if title:
                # "#####" and deeper, which the model sometimes uses inside a topic, render as one sub-heading level.
                level = min(len(heading_match.group(1)), 5)
                in_topics = level == 2 and title.rstrip(":").strip() == _TOPICS_HEADING
                numbered = _NUMBERED_RE.match(title)
                link = topic_links.pop(numbered.group(1).rstrip(".)"), None) if level in (3, 4) and numbered else None
                top = _write_heading(pdf, title, level)
                if link is not None:  # a topic starts its page; a sub-topic usually doesn't
                    pdf.set_link(link, page=pdf.page_no(), y=top if level == 4 else 0)
            continue

        topic_match = _NUMBERED_RE.match(line.strip()) if in_topics else None
        if topic_match:
            number = topic_match.group(1).rstrip(".)")
            topic_links[number] = pdf.add_link(page=1)
            _write_toc_item(pdf, number, topic_match.group(2).strip(), topic_links[number])
            continue

        list_match = _LIST_RE.match(line)
        if list_match:
            _write_list_item(pdf, list_match.group(1).strip())
            continue

        _write_paragraph(pdf, line.strip())


def _add_back_cover(pdf: FPDF, course_name: str = None) -> None:
    pdf.page_bg = BACK_COVER_BG
    pdf.rule_color = BACK_COVER_RULE_COLOR
    pdf.chapter_label = None  # the back cover belongs to no chapter
    pdf.chapter_link = None
    pdf.add_page()

    pdf.set_y(pdf.h / 2 - 20)
    pdf.set_font(FONT_FAMILY, style="B", size=22)
    pdf.set_text_color(*HEADING_COLOR)
    pdf.multi_cell(w=pdf.epw, h=14, text="בהצלחה במבחן!", align="C")

    if course_name:
        pdf.ln(4)
        pdf.set_font(FONT_FAMILY, size=12)
        pdf.set_text_color(*INK_COLOR)
        pdf.multi_cell(w=pdf.epw, h=8, text=course_name, align="C")


def build_pdf(sections: List[str], output_path: Path, course_name: str = None,
              chapter_titles: Optional[List[str]] = None, page_offset: int = 0,
              back_cover: bool = True, chapter_starts: Optional[List[int]] = None) -> Path:
    """sections[0] is the cover page, the rest are one per unit. Each
    section starts on a new page. A yellow, notebook-ruled back cover is
    appended after the last section.

    `chapter_titles` names the unit behind each section after the cover
    (so sections[i] is chapter_titles[i - 1]). It drives both the running
    chapter header on every page and the cover's clickable contents list.

    For adding chapters to an existing PDF (src/add_to_pdf.py): `page_offset` is added to every printed
    page number, `back_cover=False` leaves the back cover out, and `chapter_starts`, when given, gets
    each chapter's first page (1-based, in this PDF).
    """
    pdf = NotebookPDF(orientation="P", format="A4")
    pdf.set_margins(left=PAGE_MARGIN, top=25, right=PAGE_MARGIN)
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.page_offset = page_offset
    _register_font(pdf)
    _shaping(pdf, False)

    # Link ids have to exist before the cover is drawn, but a chapter's real
    # target page is only known once that chapter starts. Seed them pointing
    # at page 1 (fpdf2 refuses to attach a link with no page assigned) and
    # retarget each below - set_link mutates the destination in place, so the
    # annotations already written on the cover follow along.
    titles = chapter_titles or []
    chapter_links = [pdf.add_link(page=1) for _ in titles]
    pdf.home_link = pdf.add_link(page=1)
    pdf.home_text = (course_name or "").strip() or None

    for idx, section_md in enumerate(sections):
        chapter_idx = idx - 1  # sections[0] is the cover, which has no chapter
        pdf.chapter_label = titles[chapter_idx] if 0 <= chapter_idx < len(titles) else None
        pdf.chapter_link = chapter_links[chapter_idx] if 0 <= chapter_idx < len(chapter_links) else None
        if pdf.chapter_link is not None:
            # Retarget before add_page: its header already attaches this link.
            pdf.set_link(pdf.chapter_link, page=pdf.page_no() + 1, y=0)
        pdf.chapter_start_page = pdf.page_no() + 1
        if chapter_starts is not None and idx > 0:
            chapter_starts.append(pdf.chapter_start_page)
        pdf.add_page()
        _render_section(pdf, section_md, chapter_links=chapter_links if idx == 0 else None)

    if back_cover:
        _add_back_cover(pdf, course_name=course_name)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(output_path))
    return output_path
