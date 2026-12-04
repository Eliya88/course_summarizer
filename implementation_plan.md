# Local Runtime Optimization Plan (`pdf_builder`, LaTeX Math, Figures & Notes)

## Goal Description

Even when every unit summary is already cached (e.g., `--combine`, `--lectures`, `--rebuild` on a single lecture, or re-running to update layout), **local PDF construction and post-processing take minutes on full courses**, and the 92-test `pytest` suite takes ~3 minutes.

Profiling (`cProfile`) against real cached course outputs in `output/` (a 9-unit, 291-page, 302-formula, 220-image course and a 15-unit, 401-formula, 252-image course) points at **six local bottlenecks**: font loading, RTL/HarfBuzz word layout, Matplotlib LaTeX rasterization, slide figure compression, annotation carry-over, and `.pptx`/digest preprocessing.

> [!WARNING]
> **The baseline numbers below come from `cProfile` runs and are inflated.** The profiler adds heavy overhead to pure-Python hotspots (`copy.deepcopy`, UAX#9 bidi), which are exactly the ones measured. A plain wall-clock check of the variable-font instancing gave **~3.4 s per weight (~7 s per build)**, not 17.2 s. Step 0 of the rollout re-measures everything with `time.perf_counter()` and no profiler; the projections are only ratios until then.

## Outcome (implemented)

Step 0 and Components 1, 2A, 3, 4 and 5 are implemented. Step B was prototyped, measured and **reverted** (see Component 2). Wall clock, `time.perf_counter()`, no profiler, on a noisy machine:

| Measure | Before | After |
| :--- | :---: | :---: |
| `build_pdf`, Deep Learning (291 pages) | 46–76 s | 18–22 s (math cache warm) |
| `build_pdf`, LLM's (214 pages) | 24–33 s | 10.5 s warm, 19.6 s cold |
| Font registration | 3–3.9 s | 0.05 s |
| `get_string_width` calls (Deep Learning) | 139k | 16.6k |
| Standalone formulas | 12.8 s | 1.3 s warm (about the same as before when cold) |
| `carry_notes` with a real previous PDF | 5.7–6.3 s | 1.65 s |
| `pytest` | 100 tests, 69 s | 109 tests, ~14 s |

**Output check against the build before this work**, both reference courses:
- Same page count. Every page's content stream is identical once each image name is replaced by a hash of its decoded pixels. fpdf2 numbers images differently now that math is passed by path, so the `/I…` names change.
- Rendered pages differ by 0 at 100 dpi, and link `/Rect`s are identical.
- The only stored bytes that change are image streams: PNGs are now zlib level 3 instead of 6, which is lossless. And the 7 opaque `.jp2` figures in Deep Learning are now embedded as JPEG (`quality=92`).

```mermaid
flowchart LR
    subgraph Current["Current local build (profiled; to be re-measured)"]
        F1["1. Variable font instancing"] --> T1["2. Per-word RTL/bidi + HarfBuzz"]
        T1 --> M1["3. plt.savefig + mathtext, no disk cache"]
        M1 --> I1["4. JP2/PNG decode + zlib"]
        I1 --> N1["5. Full-PDF note carry scan, once per old PDF"]
    end

    subgraph Optimized["Planned"]
        F2["1. Cached static TTFs"] --> T2["2. Width memo + state guards (then maybe RTL run merging)"]
        T2 --> M2["3. Shared MathTextParser + versioned disk cache"]
        M2 --> I2["4. JP2 -> JPEG passthrough, lossless PNG tuning"]
        I2 --> N2["5. Annotated-page scan + single-pass carry"]
    end
```

### Baseline vs. Projected Impact Summary

Baselines are the profiled figures and overstate absolute times (see the warning above); re-measure before treating any row as a target.

| Component / Phase | Root Cause Found in Profiling | Baseline (9-unit course, profiled) | Plan | Risk |
| :--- | :--- | :---: | :--- | :---: |
| **1. Font Registration** ([pdf_builder.py](src/pdf_builder.py#L127-L135)) | `PlaypenSansHebrew.ttf` is a variable font; `add_font(..., variations=...)` runs `instantiateVariableFont` **2× per build** before drawing anything. Also a large part of `pytest` runtime (every test that builds a PDF pays it). | 17.2 s profiled; **~7 s wall clock** | Static TTFs cached on disk → ~0.2 s | None (same outlines and advances) |
| **2. RTL/Bidi Word Layout** ([pdf_builder.py](src/pdf_builder.py#L350-L477)) | `word_width()` is uncached (~3.3 calls per token); every word is its own `pdf.cell()`, each running HarfBuzz + pure-Python UAX#9; `set_font`/`set_text_shaping` are re-applied on every call. | ~165 s profiled | Step A: memoize widths + guard font/shaping state (no output change). Step B, only if still needed: merge runs of Hebrew words into one cell. | A: none. B: changes text order in the PDF (see Component 5) |
| **3. LaTeX Math Rendering** ([pdf_builder.py](src/pdf_builder.py#L287-L326), [L521-L625](src/pdf_builder.py#L521-L625)) | `_render_math_image` creates a full `plt.figure` + `savefig(bbox_inches="tight")` per formula; inline math re-creates `MathTextParser("agg")` per call; nothing persists across CLI runs (inline math is already memoized *within* a build via `_inline_math_cache`). | ~52 s profiled (~67 s on 401 formulas) | Shared parser, no pyplot, versioned global disk cache | Low: visually equivalent, not pixel-identical |
| **4. Slide Figure Embedding** ([pdf_builder.py](src/pdf_builder.py#L627-L650)) | fpdf2 2.8.9 passes JPEG through as `DCTDecode`, but decodes `.jp2` and `.png` and recompresses them with zlib level 6 on every build. The caches hold 196 `.jpg`, 314 `.png`, 14 `.jp2`. (`_write_image`'s `Image.open(...).size` reads only the header, so it is not a second decode.) | ~38 s profiled | `.jp2` → `.jpg`; PNGs stay lossless with a lower zlib level and a size cap | Low; changes figure hashes (see Component 5) |
| **5. Highlight & Note Carry-Over** ([keep_notes.py](src/keep_notes.py#L59-L220), [main.py](main.py#L177-L178)) | `_all_lines(old_pdf)` scans all 291 pages even when only a few have notes; `new_pdf` computes every char box on every page; `--combine` re-scans, re-clones and rewrites `output_path` once per range PDF. | 14.5 s profiled (35–45 s on `--combine`) | Scan only the old PDF's annotated pages, pre-filter new pages by text, one pass for all old PDFs | Low, if the line lists stay identical on both sides |
| **6. Pre-Processing & CLI Startup** ([slides.py](src/slides.py), [course_context.py](src/course_context.py), [main.py](main.py#L41-L46)) | One PowerShell + PowerPoint launch per `.pptx`; course digest re-extracts all PDFs when one changes; heavy top-level imports. These only run on the first summarization (API time dominates) or at startup. | 2.1 s startup (+35–60 s once per `.pptx` course) | Deferred: see "Later" | — |

---

## User Review Required

> [!IMPORTANT]
> **Visual & Layout Fidelity:** Steps that cannot change the output (font cache, width memo, state guards, carry-over scan scope) must produce byte-identical page content. Steps that do change bytes (math renderer, image encoding, RTL run merging) must be visually equivalent within a raster-diff tolerance and must not lose carried-over highlights. Every existing test in `tests/` plus the new checks below must pass.

> [!WARNING]
> **Highlight carry-over compatibility.** `keep_notes` matches old and new lines by (a) each line's characters in **the order they are stored in the PDF** (`sorted(g)` sorts by character index, [keep_notes.py:82](src/keep_notes.py#L82)) and (b) a SHA-1 of each image's **stored, encoded bytes** ([keep_notes.py:89](src/keep_notes.py#L89)). Anything that changes the storage order of text or the encoding of an image makes the next rebuild silently drop the user's highlights and pen strokes on those lines/figures. This plan therefore:
> - changes line keys to visual order (sort a line's characters by x) **before** any change to how text is drawn, and
> - accepts a **one-time** loss of pen strokes anchored on re-encoded figures and formula images, announced in the release notes (or decides to key images independently of their encoding — see Open Question 4).

---

## Decisions

1. **Static font weights (`420` & `750`): lazy local cache (Option A).** Generate `PlaypenSansHebrew-w420-<tag>.ttf` / `-w750-<tag>.ttf` once into `data_dir() / "cache" / "fonts"`, where `<tag>` is a short hash of the source font's bytes plus the `fontTools` version. The first run on a machine pays ~7 s once. No modified font binaries are committed to the repo (also avoids questions under the Open Font License's reserved-font-name clause), and [course_summarizer.spec](packaging/course_summarizer.spec) is unchanged.
2. **Slide figures: only `.jp2` becomes `.jpg`.** JPEG-2000 sources are converted to RGB JPEG (`quality=92`) so fpdf2 passes them through. Opaque `.png` figures and `_vec.png` chart renders **stay PNG**: JPEG would add ringing around their text and thin lines. Their cost is cut losslessly instead (Component 4).
3. **Math raster cache: global** under `data_dir() / "cache" / "math"`, with a versioned key (Component 3).

## Open Questions

4. **Figure anchors across re-encoding.** Pen strokes anchored on a figure or formula image are matched by a hash of the image's encoded bytes, so the `.jp2` → `.jpg` change and the new math PNG encoding drop them once. Options:
   - **(a) Accept the one-time loss** and say so in the release notes. Simplest; only affects ink drawn directly on the 14 `.jp2` figures and on math images.
   - **(b) Key images independently of encoding**, e.g. by pixel size plus position on the page, or by a hash of a small downscaled decode. Survives any future re-encoding, but changes matching semantics and costs a decode per image during carry-over.
   - *Recommendation:* (a) now; revisit (b) only if figure ink turns out to be common.
   - **Resolved in implementation:** image keys are now a SHA-1 of the image's **decoded** data (`FPDFImageObj_GetImageDataDecoded`), so a different zlib level no longer changes them. Formula PNGs are byte-identical to before (Component 3), so ink on formulas is kept. The only ink still dropped once is on the 7 opaque `.jp2` figures that are now JPEG, because JPEG changes their pixels.

---

## Proposed Changes

### Step 0: Wall-Clock Baseline

- Add a small script in the scratch area (not committed) that times `build_pdf` on the two reference courses' cached sections, `carry_notes` with a real `_previous.pdf`, and the full `pytest` run, using `time.perf_counter()` and no profiler.
- Record the numbers in this plan, and re-run after each component. A component whose measured gain is negligible is dropped rather than merged.

---

### Component 1: Font Registration

#### [MODIFY] [pdf_builder.py](src/pdf_builder.py)
- **Cached static font instantiation (`_register_font`, lines 127–135):**
  - Add `_static_font_path(weight: int) -> Path` returning `data_dir() / "cache" / "fonts" / f"PlaypenSansHebrew-w{weight}-{tag}.ttf"`. On a miss, instantiate once via `fontTools.varLib.instancer.instantiateVariableFont`, write to a temp file and `os.replace` it into place (safe if two processes race).
  - Call `pdf.add_font(FONT_FAMILY, style=..., fname=str(static_path))` with **no `variations` argument**.
  - Also keep the paths in a module-level dict so `pytest` and repeated builds in one process skip even the disk check.
- Dropped from the earlier draft: batching the header's ruled lines into one path and caching the header's two string widths. They save content-stream bytes and two calls per page, rely on the private `_out`, and are not measurable next to the rest.

---

### Component 2: RTL/Bidi Rich-Text Measurement

Done in two steps. Step B only happens if Step A's measured result leaves layout as the dominant cost.

#### Step A — [MODIFY] [pdf_builder.py](src/pdf_builder.py) (no output change)
- **Font & shaping state guards (`_shaping`, lines 343–348; `word_width`, lines 375–377):**
  - Track the current `(family, style, size)` and shaping direction on `NotebookPDF`, and skip `set_font` / `set_text_shaping` when unchanged. Invalidate the tracked state in `add_page()` (fpdf2 saves and restores font state around `header()`/`footer()`) and wherever `header()` changes shaping.
- **Memoized widths:**
  - Memoize `word_width(text, bold, size)` in a per-document dict keyed by `(text, bold, size)` (widths are measured under the current shaping, so include the shaping direction in the key if it can differ at the call site).
  - Memoize `_bidi_pieces(word)` with `@lru_cache(maxsize=16384)`.
  - Store each token's width once in the token pass and reuse it in `fit_pieces`, `token_width` and the drawing loop.
- **Check:** page content streams byte-identical to the current build on both reference courses.
- **As implemented:** the `set_font` guard wasn't needed, because fpdf2 already returns early when nothing changes. `_shaping` skips `set_text_shaping` when the script and language already match. Widths are memoised per document, keyed by `(text, bold, size, script)`. The whole file is identical apart from `/CreationDate` and `/ID`.

#### Step B — [MODIFY] [pdf_builder.py](src/pdf_builder.py) + [keep_notes.py](src/keep_notes.py) (optional; changes text order)
- **Prerequisite, same change:** in `_page_lines` ([keep_notes.py:82](src/keep_notes.py#L82)), build each line's key from its characters **sorted by x position** (the char box's left edge) instead of by character index. Both PDFs are re-read at carry time, so this also works on PDFs built before the change. Ship this first or together with the merging, never after.
- **Merging Hebrew runs per wrapped line (`_write_richtext`, lines 446–470):**
  - Keep `_tokenize_words` and the greedy line-wrapping loop **unchanged**, so every word wraps onto the same line as today.
  - In the drawing loop, merge contiguous non-math tokens on one line that share `is_bold` and consist **only of Hebrew letters plus punctuation** (no Latin, digits or Greek). Note that `_bidi_pieces` only treats `[A-Za-z0-9]` as left-to-right, so a Greek-only token counts as a single RTL piece and must be excluded explicitly.
    ```python
    # 10 Hebrew words -> 1 pdf.cell() + 1 shaping/bidi pass instead of 10.
    joined = " ".join(run_words)
    run_span = sum(run_widths) + space_w * (len(run_words) - 1)
    x -= run_span
    pdf.set_xy(x, y)
    pdf.cell(w=run_span, h=h, text=joined, align="R")
    x -= space_w
    ```
  - Every other token (mixed pieces like `"ו-T = 2"`, `"Models:"`, list numbers, Greek, inline math) keeps the existing piece-by-piece placement.
- **Checks:** raster diff against Step A within sub-pixel tolerance; same line breaks, page count and link `/Rect`s; and a carry-over test that highlights made on a pre-change PDF land on a post-change PDF.
- **Measured and reverted.** Step B failed the sub-pixel check: a word measured on its own is about 0.17 mm wider than the same word inside a shaped run, so a merged run of 13 words was 2.2 mm narrower and left visible gaps. Placing the run's words to the old positions would need justification, and `cell()` refuses `align="J"`. After Step A, layout is no longer the dominant cost, so Step B is not worth the change in output. The line keys in `keep_notes` remain in storage order.

---

### Component 3: Shared `MathTextParser` & Versioned Math Disk Cache

#### [MODIFY] [pdf_builder.py](src/pdf_builder.py)
- **Remove `import matplotlib.pyplot as plt` (line 22).** Only `MathTextParser` and `FontProperties` are needed. Create one shared `_MATH_PARSER = MathTextParser("agg")` and an `@lru_cache` `_font_prop(size_pt)` instead of building both on every inline expression.
- **Rewrite `_render_math_image` & `_write_formula` (lines 521–625):**
  - Replace `plt.figure` + `savefig(bbox_inches="tight", pad_inches=0.08)` with `_MATH_PARSER.parse(f"${tex}$", dpi=_MATH_DPI, prop=_font_prop(_MATH_FONT_SIZE))`, padding the alpha array by `round(0.08 * _MATH_DPI)` px and colouring it like `_render_inline_math` does.
  - The result is **visually equivalent, not pixel-identical**, to the current `savefig` output (the tight bounding box is computed differently). Verify with a raster-diff tolerance and by eye on boxed formulas and `\begin{cases}` splits.
  - Return `(path_or_bytes, px_w, px_h)` so `_write_formula` no longer re-opens the PNG.
- **Persistent disk cache for standalone and inline math:**
  - Store PNGs under `data_dir() / "cache" / "math"`, named `<hash>_<w>x<h>x<depth>.png` so dimensions need no sidecar file.
  - The key hashes the **final mathtext string** (after `_to_mathtext`, `_bold_mathtext` and `_split_cases`), plus `kind`, size, colour, bold, underline, `_MATH_DPI`, `matplotlib.__version__` and a `_MATH_RENDER_VERSION` constant bumped whenever the rendering code changes. Without this, a later fix to the LaTeX rewrite rules would keep serving stale images.
  - Pass the cached `Path` to `pdf.image(...)`: fpdf2 then finds it in its image cache by path string instead of MD5-hashing the bytes on every repeat.
  - Parse failures are cached in memory for the build, and on disk only as a sentinel under the same versioned key.
- **Release note:** pen strokes drawn directly on formula images are dropped once, because the image bytes change (Open Question 4).
- **As implemented, which differs from the bullets above:**
  - The parse-based renderer was built and measured. Its formulas looked the same, but their pixel sizes differed by a few pixels, and that moved page breaks on 122 of 291 pages. Rounding the parse's size doesn't reproduce `savefig`'s tight box.
  - So on a cache miss, standalone formulas are still drawn with the old `savefig(bbox_inches="tight", pad_inches=0.08)`. It uses a bare `Figure` + `FigureCanvasAgg` instead of pyplot, which gives the same bytes. The PNG is stored in the disk cache as it is.
  - `savefig` is deterministic within and across processes, and `_MATH_RENDER_VERSION` is 2. The output is byte-identical to before, so ink on formulas survives. The speed-up comes from the disk cache, so a cold build costs what it did before.
  - Inline math uses the shared parser as planned. It is pixel-identical (556 expressions checked).
  - pyplot is no longer imported.

---

### Component 4: Slide Figure Embedding

#### [MODIFY] [pdf_utils.py](src/pdf_utils.py)
- **`extract_main_image` (lines 131–152):** keep native `.jpg`/`.jpeg` bytes as they are. Save extracted JPEG-2000 images as RGB `.jpg` (`quality=92`). Everything else stays `.png`.

#### [MODIFY] [pdf_builder.py](src/pdf_builder.py)
- **Existing caches (`_write_image`, lines 627–650):** when the path is a `.jp2`, convert it once to a `.jpg` sibling (next to it in `cache/images/`) and embed that, so already-cached courses benefit without `--no-cache`.
- **PNG cost, lossless:**
  - Lower `fpdf.SETTINGS.compression_level` (fpdf2 passes it to `zlib.compress`) for image streams, after measuring its effect on build time and output size.
  - If an image is far larger than it can be shown (wider than ~2400 px at 80% of the A4 text width), downscale it once into a cached sibling.
- **Release note:** pen strokes drawn directly on the 14 `.jp2` figures are dropped once (Open Question 4).
- **As implemented:**
  - `IMAGE_SETTINGS.compression_level = 3`. It only affects image streams, and the PDF is about 2.3% larger.
  - A `.jp2` with any transparency becomes `.png` instead of `.jpg`, so see-through areas stay that way.
  - The downscale cap was dropped: no figure in the reference courses needs it.
  - The conversion is `embeddable_figure()` in `pdf_utils.py`, which `_write_image` calls.

---

### Component 5: Selective Page Scanning & Single-Pass Merge in `keep_notes`

**Invariant:** for a given PDF, the list of lines (text lines **and** images, including inline-math images) must be the same regardless of which notes are being carried, and must be built the same way for the old and the new PDF. Inline-math images are lines today and act as before/after context in `_find`; this plan keeps them.

#### [MODIFY] [keep_notes.py](src/keep_notes.py)
- **Old PDF: scan only annotated pages (`carry_notes`, lines 160–167).** Compute `note_pages = {p for p, _ in notes}` and run `_page_lines` only on those pages (a few instead of 291).
- **New PDF: text pre-filter.** Compute the first-line key of each anchored note on the old pages. On each new page, read the page text once (`get_text_range()`, whitespace removed) and run the full `_page_lines` only on pages whose text could contain one of those keys. Other pages get an empty line list (they cannot match: `_find` starts from `index[keys[0]]`).
  - Make the test a superset check: if a key's characters are not guaranteed to be contiguous in the page text (in particular after Step B's x-ordering), test each key's character multiset or fall back to scanning the page. A missed page loses a highlight; an extra page only costs time.
  - Image-anchored notes: always include pages that contain any image when a wanted key starts with `image:`.
- **Image scan cost:** keep scanning images on every scanned page (per the invariant), but count and filter them with raw `pypdfium2.raw` calls (`FPDFPage_CountObjects`, `FPDFPageObj_GetType`) instead of `page.get_objects(filter=...)`, which wraps every object on the page in Python.
- **`carry_notes_many(old_pdfs, new_pdf)` for `--combine`:** scan `new_pdf` once, clone it once, merge notes from every old PDF with the existing `present` de-duplication, write once. Keep `carry_notes(old_pdf, new_pdf)` as a one-element wrapper so existing callers and tests are unchanged.

#### [MODIFY] [main.py](main.py)
- Replace the loop at lines 177–178 with one `carry_notes_many(previous, output_path)` call, keeping the per-PDF reporting and the "never lose the new PDF" error handling of `_carry_notes`.

**As implemented:**
- A text key counts as present when it is a substring of the page text (whitespace and `\x00` removed). Keys stay in storage order because Step B was reverted.
- An old PDF that can't be read gets its own `Result.error`, and the other old PDFs are still carried.
- Lines were checked to be identical to a full scan on every page, and the carried annotations are identical.

---

### Later (not in this round)

Low value for cached builds; revisit only if Step 0 shows they matter.

- **Batch `.pptx` conversion** ([slides.py](src/slides.py), [config.py](src/config.py)): one PowerShell + PowerPoint session for all uncached decks. Only helps the first run of a `.pptx` course; must keep a per-deck timeout and not abort the batch on one bad deck.
- **Per-file text cache for the course digest** ([course_context.py](src/course_context.py), [pdf_utils.py](src/pdf_utils.py)): only helps when a course's deck set changes. The digest is already cached by fingerprint and skipped entirely on `--combine`.
- **Reuse `PdfReader` in `extract_main_image`:** only runs during summarization, where API time dominates.
- **Deferred imports in `main.py`:** `main.py` also imports `src.pipeline`, which loads the Anthropic client. Measure with `python -X importtime main.py --help` before promising a startup figure.
- **Header ruled-line batching and header width caching:** see Component 1.

---

## Rollout Order

1. Step 0: wall-clock baseline.
2. Component 1: static font cache.
3. Component 2, Step A: width memo + state guards.
4. Component 3: math renderer + disk cache.
5. Component 5: annotated-page scan, text pre-filter, `carry_notes_many`.
6. Component 4: `.jp2` → `.jpg`, PNG compression tuning.
7. Re-measure. Only if layout still dominates: Component 2, Step B, together with the x-ordered line keys.

Each step is its own commit with its before/after timing.

---

## Verification Plan

### Automated Tests
1. **Full existing suite (regression + timing):**
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
   All existing tests in `tests/` must pass (RTL/bidi tokenization, topic numbers, English quote wrapping, inline & standalone math, `\boldsymbol` + underline metrics, TOC/chapter/home links, vector chart cropping, template background filtering, `keep_notes` shifting/de-duplication). Record the wall-clock time before and after.

2. **New targeted tests (`tests/test_slide_images.py`, `tests/test_keep_notes.py`):**
   - **No-change steps:** for Component 1 and Component 2 Step A, page content streams are byte-identical to a build without the change.
   - **RTL run merging (Step B only):** a mixed Hebrew/English/Greek/math/bullet/link section rendered with and without merging has the same page count, line breaks and link `/Rect`s, and a raster diff (`pypdfium2` render, `np.abs(a - b)`) within sub-pixel tolerance.
   - **Line keys are order-independent:** a line drawn word by word and the same line drawn as one merged cell produce the same `_page_lines` keys.
   - **Carry-over across the upgrade:** highlights made on a PDF built *before* a step land in the same places on a PDF built *after* it (for each step that changes bytes).
   - **Math cache:** cold vs. warm `_render_math_image` / `_render_inline_math` give identical dimensions and depth; changing `_MATH_RENDER_VERSION` misses the cache; invalid LaTeX (`\frac{`) still falls back to text.
   - **`keep_notes` scope:** `carry_notes` with page filtering gives the same `Result` and annotations as a full scan; `carry_notes_many` equals calling `carry_notes` once per old PDF, for both text highlights and figure ink.

### Manual Verification
1. **End-to-end `--combine` benchmark:** run `.\.venv\Scripts\python.exe main.py --course-dir <Course> --combine` on a math- and figure-heavy course (`Deep Learning` or `LLM's`) twice (cold math cache, then warm) and record wall-clock times.
2. **Visual inspection:** open `<Course>_summary.pdf` next to `<Course>_summary_previous.pdf` and check:
   - Playpen Sans Hebrew regular (`420`) and bold (`750`) weights, and the Arial fallback for Greek (`α, β, λ, σ`).
   - Right alignment, bullet indentation, English phrase order, `3.2` sub-topic numbers.
   - Boxed `@@F@@` equations, `\begin{cases}` splits, bold + underlined inline math terms.
   - Slide figures (raster photos, diagrams, vector charts): no compression artefacts on PNG figures.
   - Carried-over highlights and notes all present; any dropped figure ink matches what the release note announces.
