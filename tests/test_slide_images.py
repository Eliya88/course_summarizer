import os
from pathlib import Path

from fpdf import FPDF
from PIL import Image

from src import pdf_builder, pdf_utils, pipeline


def make_deck(tmp_path):
    """2-page PDF: page 1 has only a tiny logo, page 2 has the logo plus a big figure."""
    logo, figure = tmp_path / "logo.png", tmp_path / "figure.png"
    Image.new("RGB", (8, 8), "red").save(logo)
    Image.frombytes("RGB", (300, 200), os.urandom(300 * 200 * 3)).save(figure)  # noise -> doesn't compress
    pdf = FPDF()
    for images in ([logo], [logo, figure]):
        pdf.add_page()
        for i, img in enumerate(images):
            pdf.image(str(img), x=10, y=10 + 60 * i, w=50)
    out = tmp_path / "deck.pdf"
    pdf.output(str(out))
    return out


def test_extract_main_image_skips_logos(tmp_path):
    deck = make_deck(tmp_path)
    img = pdf_utils.extract_main_image(deck, 2, tmp_path / "imgs")
    assert img is not None and img.stat().st_size >= pdf_utils.MIN_IMAGE_BYTES
    assert Image.open(img).size == (300, 200)
    assert pdf_utils.extract_main_image(deck, 1, tmp_path / "imgs") is None
    assert pdf_utils.extract_main_image(deck, 9, tmp_path / "imgs") is None
    assert pdf_utils.extract_main_image(deck, 0, tmp_path / "imgs") is None


def test_resolve_images_rewrites_valid_markers_and_drops_the_rest(tmp_path):
    deck = make_deck(tmp_path)
    body = "before\n@@IMG@@ 1 2\nmiddle\n@@IMG@@ 1 1\n@@IMG@@ 2 2\nafter"
    out = pipeline._resolve_images(body, [deck], tmp_path / "imgs")
    lines = out.splitlines()
    img_lines = [line for line in lines if line.startswith("@@IMG@@")]
    assert len(img_lines) == 1 and Path(img_lines[0].split(" ", 1)[1]).exists()
    assert [line for line in lines if line and not line.startswith("@@IMG@@")] == ["before", "middle", "after"]


def test_build_pdf_draws_images_and_skips_bad_ones(tmp_path):
    img = pdf_utils.extract_main_image(make_deck(tmp_path), 2, tmp_path / "imgs")
    section = f"# Unit\n### \n### 1. Topic\ntext\n@@IMG@@ {img}\n@@IMG@@ {tmp_path / 'gone.png'}\nmore"
    out = pdf_builder.build_pdf(["# Cover", section], tmp_path / "out.pdf", chapter_titles=["Unit"])
    assert out.exists()


def test_two_figures_glued_onto_one_line_are_both_drawn(tmp_path, monkeypatch):
    """Summaries cached before the pipeline fix can hold "@@IMG@@ a.png@@IMG@@ b.png"."""
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    for p in (a, b):
        Image.new("RGB", (300, 200), "blue").save(p)
    drawn = []
    monkeypatch.setattr(pdf_builder, "_write_image", lambda pdf, path, top_gap=4.0: drawn.append(path))
    pdf = pdf_builder.NotebookPDF()
    pdf_builder._register_font(pdf)
    pdf.add_page()
    pdf_builder._render_section(pdf, f"text\n@@IMG@@ {a}@@IMG@@ {b}\n@@IMG@@ {a}")
    assert drawn == [str(a), str(b), str(a)]


def test_empty_heading_is_skipped(monkeypatch):
    headings = []
    monkeypatch.setattr(pdf_builder, "_write_heading", lambda pdf, text, level: headings.append(text))
    monkeypatch.setattr(pdf_builder, "_write_paragraph", lambda pdf, text: headings.append("para:" + text))
    pdf_builder._render_section(None, "### \n###\n### 2. Real")
    assert headings == ["2. Real"]


def test_deep_heading_is_a_sub_heading_not_text(monkeypatch):
    seen = []
    monkeypatch.setattr(pdf_builder, "_write_heading", lambda pdf, text, level: seen.append((text, level)))
    monkeypatch.setattr(pdf_builder, "_write_paragraph", lambda pdf, text: seen.append("para:" + text))
    pdf_builder._render_section(None, "#### Word2Vec\n##### CBOW")
    assert seen == [("Word2Vec", 4), ("CBOW", 5)]


def test_unsupported_latex_is_rewritten_for_mathtext():
    import matplotlib
    from matplotlib.mathtext import MathTextParser
    matplotlib.use("Agg")
    parser = MathTextParser("path")
    for body in [
        r"P(x_t \mid x_1, \ldots, x_{t-1}) = \operatorname{softmax}\big(f_\theta(x_1, \ldots, x_{t-1})\big)",
        r"t_1 =^{\varepsilon} t_2 \iff |t_2 - t_1| \leq \varepsilon",
        r"f(x) \xrightarrow{\text{Fourier Transform}} F(\omega)",
        r"\Bigl( a \Bigr) \implies b",
        r"MTTF = \frac{\#items\ tested}{\#items\ failed}",
        r"z = \begin{bmatrix} -\,w_1^T\,- \\ -\,w_2^T\,- \end{bmatrix} \begin{pmatrix} a & b \\ c & d \end{pmatrix}",
    ]:
        parser.parse(f"${pdf_builder._to_mathtext(body)}$")  # raises if still unsupported
    assert pdf_builder._to_mathtext(r"\bigcup_i A_i") == r"\bigcup_i A_i"  # real commands untouched


def test_long_english_quote_wraps_inside_the_margins():
    pdf = pdf_builder.NotebookPDF()
    pdf_builder._register_font(pdf)
    pdf.add_page()
    cells = []
    pdf.cell = lambda w, h, text: cells.append((pdf.get_x(), w))
    quote = '"Write an essay about how aluminium cans are used in food storage. Include keywords waste, material and meal."'
    pdf_builder._write_richtext(pdf, "דוגמה: " + quote, size=11.5, prefix="• ")
    assert len(cells) > 3  # the quote was split across lines
    assert all(x >= pdf.l_margin - 0.01 and x + w <= pdf.w - pdf.r_margin + 0.01 for x, w in cells)


def test_english_after_a_hebrew_prefix_stays_in_one_chunk():
    words = [w for w, _ in pdf_builder._tokenize_words("Tokens ו-Language Models של **ה-BPE** מודל")]
    assert words == ["Tokens", "ו-Language Models", "של", "ה-BPE", "מודל"]


def test_list_number_before_english_stays_its_own_token():
    words = [w for w, _ in pdf_builder._tokenize_words("3. ImageNet ורשתות")]
    assert words == ["3.", "ImageNet", "ורשתות"]
    assert [w for w, _ in pdf_builder._tokenize_words("**3. ImageNet** ורשתות")][:2] == ["3.", "ImageNet"]
    assert [w for w, _ in pdf_builder._tokenize_words("1.5 GPUs")] == ["1.5 GPUs"]  # not a list number
    # A sub-topic's number stays at the right edge when its title is English.
    assert [w for w, _ in pdf_builder._tokenize_words("2.1 LINE", numbered=True)] == ["2.1", "LINE"]
    assert [w for w, _ in pdf_builder._tokenize_words("**2.2 node2vec**", numbered=True)] == ["2.2", "node2vec"]


def test_chapter_topic_list_links_to_each_topic(tmp_path):
    pypdf = __import__("pypdf")
    section = "# Unit\n\n## נושאים:\n\n1. First\n2. Second\n\n### 1. First\n\nbody\n\n### 2. Second\n\nbody"
    out = pdf_builder.build_pdf(["# Cover", section], tmp_path / "out.pdf", chapter_titles=["Unit"])
    reader = pypdf.PdfReader(out)
    page_of = {p.indirect_reference.idnum: i for i, p in enumerate(reader.pages)}
    # Page 2 is the chapter page with the topic list; topics start pages 3 and 4.
    links = [(float(a.get_object()["/Rect"][1]), page_of[a.get_object()["/Dest"][0].idnum])
             for a in reader.pages[1]["/Annots"]]
    header = sorted(t for y, t in links if y > 780)
    assert header == [0, 1]  # the PDF's first page, and the running lecture name to the lecture's first page
    assert [t for y, t in links if y <= 780] == [2, 3]


def test_running_lecture_name_links_to_lecture_first_page(tmp_path):
    pypdf = __import__("pypdf")
    long = "\n\n".join(f"- נקודה {i} עם טקסט שממלא את העמוד" for i in range(60))
    sections = ["# Cover", "## A\n\n" + long, "## B\n\n" + long]
    out = pdf_builder.build_pdf(sections, tmp_path / "out.pdf", chapter_titles=["L1", "L2"])
    reader = pypdf.PdfReader(out)
    page_of = {p.indirect_reference.idnum: i for i, p in enumerate(reader.pages)}
    heads = {}
    for i, page in enumerate(reader.pages):
        for a in page.get("/Annots") or []:
            a = a.get_object()
            if float(a["/Rect"][1]) > 780 and float(a["/Rect"][0]) > 300:  # the lecture name, top right
                heads[i] = (page_of[a["/Dest"][0].idnum], round(float(a["/Rect"][2])))
    firsts = sorted({t for t, _ in heads.values()})
    assert len(firsts) == 2 and len(heads) > 2  # each lecture spans pages, every page links to its start
    assert all(t == max(f for f in firsts if f <= i) for i, (t, _) in heads.items())
    assert len({right for _, right in heads.values()}) == 1  # same spot on every page, even mid-bullet


def test_lecture_first_page_links_to_the_pdf_first_page(tmp_path):
    pypdf = __import__("pypdf")
    long = "\n\n".join(f"- נקודה {i} עם טקסט שממלא את העמוד" for i in range(60))
    sections = ["# Cover", "## A\n\n" + long, "## B\n\n" + long]
    out = pdf_builder.build_pdf(sections, tmp_path / "out.pdf", chapter_titles=["L1", "L2"])
    reader = pypdf.PdfReader(out)
    page_of = {p.indirect_reference.idnum: i for i, p in enumerate(reader.pages)}
    home, lecture_starts = {}, set()
    for i, page in enumerate(reader.pages):
        for a in page.get("/Annots") or []:
            a = a.get_object()
            if float(a["/Rect"][1]) > 780:
                target = page_of[a["/Dest"][0].idnum]
                if float(a["/Rect"][2]) < 300:  # top left
                    home[i] = target
                else:  # the lecture name links to the lecture's first page
                    lecture_starts.add(target)
    assert len(lecture_starts) == 2 and len(reader.pages) > 5
    assert home == {p: 0 for p in lecture_starts}  # only on each lecture's first page


def test_inline_latex_becomes_plain_text():
    plain = lambda s: pdf_builder._INLINE_MATH_RE.sub(lambda m: pdf_builder._plain_math(m[1]), s)
    assert plain("טמפרטורה $T > 0$ בחזקה $1/T$") == "טמפרטורה T > 0 בחזקה 1/T"
    assert plain(r"רצף $x_1, \ldots, x_{t-1}$ ו-$\frac{1}{|V|}$") == "רצף x_1, …, x_(t-1) ו-1/(|V|)"
    assert plain(r"$P_{\mathrm{LM}}(W)$ עם $\lambda$") == "P_(LM)(W) עם λ"
    code = "'for', '$', '1' ... for $1 billion"
    assert plain(code) == code


def test_inline_latex_term_is_typeset_as_math():
    s = pdf_builder._split_inline_math
    assert s(r"\log \sigma(f(n_i) \cdot f(u)):", bold=True) == ("", r"\log \sigma(f(n_i) \cdot f(u))", ":")
    assert s(r"\sigma(z) = 1/(1 + e^{-z}).") == ("", r"\sigma(z) = 1/(1 + e^{-z})", ".")
    assert s("n_i") == ("", "n_i", "")
    assert s("f(u):", bold=True) == ("", "f(u)", ":")  # a bold symbol term with no LaTeX in it
    assert s("f(u)") is None and s("AI:", bold=True) is None and s("1.5") is None
    assert s(r"the loss \mathcal{L}") is None  # English words stay text
    assert s("file_name.txt") is None and s("https://a.com/x_y") is None
    assert pdf_builder._render_inline_math(r"\sum_{j=1}^{k}", 11.5)
    assert pdf_builder._render_inline_math(r"\frac{", 11.5) is None


def test_bold_term_is_bold_down_to_its_subscripts_and_underlined():
    b = pdf_builder._bold_mathtext
    # Each symbol on its own, so subscripts get bold too; "·" stays out to keep its spacing.
    assert b(r"\sigma(f(n_i) \cdot f(u))") == (r"\boldsymbol{\sigma}\boldsymbol{(f(n}_\boldsymbol{i}\boldsymbol{)} "
                                               r"\cdot \boldsymbol{f(u))}")
    assert b(r"\log x") == r"\mathbf{log}\, \boldsymbol{x}"
    assert b(r"\frac{1}{T} \sum_{t=1}^{T} x_t") == (r"\frac{\boldsymbol{1}}{\boldsymbol{T}} \sum_{\boldsymbol{t}"
                                                    r"=\boldsymbol{1}}^{\boldsymbol{T}} \boldsymbol{x}_\boldsymbol{t}")
    assert b(r"(-f(n))") == r"\boldsymbol{(-f(n))}"  # a sign keeps its place
    body = r"\mathbb{E}_{n \sim P_n} [\log \sigma(-f(n) \cdot f(u))]"
    plain = pdf_builder._render_inline_math(body, 11.5)
    bold = pdf_builder._render_inline_math(body, 11.5, bold=True, underline=True)
    heading = pdf_builder._render_inline_math(body, 11.5, bold=True)
    assert bold[2] > plain[2] and bold[3] > plain[3]  # the underline hangs below the baseline
    assert heading[2] == plain[2] and heading[1] > plain[1] * 0.98  # bold, no underline


def test_build_pdf_typesets_formula_explanation_bullets(tmp_path):
    md = "### 1. נושא\n@@F@@ \\sigma(z)\nכאשר:\n- **\\sigma(z)**: הסיגמואיד, \\sigma(z) = 1/(1 + e^{-z}).\n- **k**: מספר."
    assert pdf_builder.build_pdf(["# שער", md], tmp_path / "out.pdf", chapter_titles=["פרק"]).exists()


def test_latin_and_math_runs_are_drawn_left_to_right():
    p = pdf_builder._bidi_pieces
    assert p("T → ∞") == [("T → ∞", True)]
    assert p("0 < k < 1") == [("0 < k < 1", True)]
    assert p("T = 1.5 ו-T = 2") == [("T = 1.5", True), (" ו-", False), ("T = 2", True)]
    assert p("מ-1.") == [("מ-", False), ("1", True), (".", False)]
    assert p("Models:") == [("Models", True), (":", False)]  # the colon stays on the RTL side
    assert p("שלום,") == [("שלום", False), (",", False)]
    assert pdf_builder._tokenize_words("**T → ∞**: טקסט", prefix="• ")[:2] == [("•", False), ("T → ∞:", True)]


def test_cases_formula_becomes_one_formula_per_case():
    rows = pdf_builder._split_cases(r"f(x) = \begin{cases} 1 & \text{if } x > 0 \\ 0 & \text{otherwise} \end{cases}")
    assert rows == [r"f(x) = 1 \quad \text{if } x > 0", r"f(x) = 0 \quad \text{otherwise}"]
    assert all(pdf_builder._render_math_image(r) for r in rows)
    assert pdf_builder._split_cases("a + b") == ["a + b"]


def test_template_background_is_not_a_figure(tmp_path):
    background, figure = tmp_path / "bg.png", tmp_path / "figure.png"
    Image.frombytes("RGB", (300, 200), os.urandom(300 * 200 * 3)).save(background)
    Image.frombytes("RGB", (200, 100), os.urandom(200 * 100 * 3)).save(figure)
    pdf = FPDF()
    for images in ([background], [background, figure], [background], [background]):
        pdf.add_page()
        for i, img in enumerate(images):
            pdf.image(str(img), x=0, y=60 * i, w=50)
    deck = tmp_path / "deck.pdf"
    pdf.output(str(deck))
    assert pdf_utils.extract_main_image(deck, 1, tmp_path / "imgs") is None
    assert Image.open(pdf_utils.extract_main_image(deck, 2, tmp_path / "imgs")).size == (200, 100)


def test_vector_chart_is_rendered_but_text_only_page_is_not(tmp_path):
    """A chart drawn as vectors (no embedded image) is rendered from the page;
    a page with only a few lines (e.g. a fraction bar) gives nothing."""
    pdf = FPDF()
    pdf.set_font("helvetica", size=12)
    pdf.add_page()
    pdf.cell(text="Formula")
    pdf.line(20, 40, 80, 40)
    pdf.add_page()
    for i in range(30):
        pdf.line(20 + 4 * i, 150, 22 + 4 * i, 100 - i)
    deck = tmp_path / "vec.pdf"
    pdf.output(str(deck))
    assert pdf_utils.extract_main_image(deck, 1, tmp_path / "imgs") is None
    img = pdf_utils.extract_main_image(deck, 2, tmp_path / "imgs")
    assert img is not None and img.name.endswith("_vec.png")
    w, h = Image.open(img).size
    assert 0 < w < 210 / 25.4 * 72 * 3 and h > 0  # cropped, not the whole page


def test_back_to_back_markers_stay_on_separate_lines(tmp_path):
    deck = make_deck(tmp_path)
    out = pipeline._resolve_images("a\n@@IMG@@ 1 2\n@@IMG@@ 1 2\nb", [deck], tmp_path / "imgs")
    lines = out.splitlines()
    assert len(lines) == 4 and all(Path(l.split(" ", 1)[1]).exists() for l in lines[1:3])


def test_vector_figure_inside_a_scaled_form_is_cropped_in_page_space(tmp_path):
    """Some exporters wrap the whole slide in a form XObject scaled up to the
    page, so the paths inside measure in tiny form units - the crop must
    still cover the chart, not a corner of the page."""
    import pypdfium2 as pdfium
    pdf = FPDF(format=(10, 10))
    pdf.add_page()
    for i in range(30):
        pdf.line(1 + 0.25 * i, 9, 1.1 + 0.25 * i, 5 - 0.1 * i)
    flat = tmp_path / "flat.pdf"
    pdf.output(str(flat))
    src = pdfium.PdfDocument(str(flat))
    doc = pdfium.PdfDocument.new()
    page = doc.new_page(600, 600)
    obj = src.page_as_xobject(0, doc).as_pageobject()
    obj.transform(pdfium.PdfMatrix().scale(20, 20))  # 28pt form -> 567pt on the page
    page.insert_obj(obj)
    page.gen_content()
    deck = tmp_path / "formed.pdf"
    doc.save(str(deck))
    img = pdf_utils.extract_main_image(deck, 1, tmp_path / "imgs")
    assert img is not None
    assert Image.open(img).size[0] > 600  # >200pt of chart, not a ~50pt corner
