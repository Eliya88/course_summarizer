# course_summarizer

Turns a course's lecture + exercise PDFs into one study PDF, using the
Claude API (Claude Haiku 5.5). Works for any course with a similar folder layout - not just
Data Science.

## Install (Windows)

1. Download `CourseSummarizer-Setup-<version>.exe` from the
   [latest release](https://github.com/Eliya88/course_summarizer/releases/latest) and run it.
   It installs for your user only (no admin rights) and adds a Start menu entry.
2. The installer isn't code-signed yet, so Windows may show **"Windows protected your PC"**.
   Click **More info**, then **Run anyway**.
3. Open **Course Summarizer** from the Start menu. The first time, it asks for two things:
   - **Your Anthropic API key.** Create one at https://console.anthropic.com (API keys) and add
     prepaid credit under Billing (minimum $5). The app keeps it in Windows Credential Manager.
   - **Your courses folder**: the folder with one subfolder per course (see the layout under
     [Usage](#usage)).

Then pick a course and press **Summarize**. Nothing else to install: Python and ffmpeg come
with the app. Transcribing recordings also needs a GPU cluster, set up once under Settings
(see [Transcribing lecture recordings](#transcribing-lecture-recordings)).

Settings, caches and logs are kept in `%LOCALAPPDATA%\Course Summarizer` (Settings > About >
Open data folder). Uninstalling (Windows Settings > Apps) removes the program and keeps them,
along with the saved key.

### Updates (straight from master)

Every push to `master` builds a fresh installer on GitHub (the `master-latest` pre-release, named
after its commit, e.g. `CourseSummarizer-Setup-1.4.0-abc1234.exe`). The app looks for one about 20
seconds after it starts and then every 3 hours; Settings > Updates > **Check now** looks right away
and shows the commit and date your copy was built from. When `master` has moved on and its
installer is built, a banner says **Update available: N new changes**, with the list under
*What's new*, and Settings gets a dot. **Update now** downloads the installer, checks its size and
SHA-256, installs it silently and reopens the app. It waits while a summary or transcription is
running, and if anything fails the installed app is left as it was and the error is shown.

A build made from a commit GitHub's `master` doesn't have (a local build, or one ahead of
`master`) says *local build* and is never offered an older version.

The installed app also has a command-line twin, `course-summarizer-cli.exe` in its install
folder (`%LOCALAPPDATA%\Programs\Course Summarizer`), which takes the same arguments as
`python main.py` below.

## Project layout and working together

One branch, `master`, holds everything, and there is one app: the Qt interface in `ui/`, the same on
Windows and on a Mac. A change made once reaches both of you.

| Folder | What it is |
|---|---|
| `src/`, `main.py`, `transcribe_cli.py`, `cluster/` | The engine: summaries, transcription, costs |
| `ui/`, `app.py` | The app's interface, on both systems (`ui/menubar.py`, `ui/macos.py`: the Mac's menu bar icon) |
| `packaging/` | The Windows installer |
| `macos_app/` | The Mac app bundle and its setup (`build.sh`) |

To change something: make a branch from `master` (`feat/...` or `fix/...`), push it, and open a pull
request into `master` for the other one to look at. Before merging, run the tests (`pytest`; the
Qt widget tests need PySide6). Keep `ui/` cross-platform: no Windows-only calls there
(use `src/paths.py` `open_path`/`reveal`), and every icon needs its Mac twin in `ui/theme.py`
(`tests/test_widgets.py` checks it). Lines main.py prints that start with `@@` are machine-readable
markers (the running cost) that the app reads.

**Languages.** The app speaks English or Hebrew (Settings → Language; Hebrew also flips the layout
right to left). Every text in `ui/` goes through `t("English text")` from `ui/i18n.py`, and its Hebrew
is in `ui/i18n_he.py`: add a line there for each new text (`tests/test_i18n.py` lists any that are
missing). Status lines that come from the engine (`src/`) stay English in the code; `tx()` in
`ui/i18n.py` translates the known ones for the screen.

## How it works

For each **unit** (one lecture, or a group of lectures on one subject) it:

1. Sends the unit's actual PDF(s) to Claude natively (so slide layout,
   diagrams, and visuals are read directly - no lossy text conversion).
2. Sends along a lightweight text digest of *every* lecture/exercise in the
   course (extracted locally, cheaply) so Claude has full-course context for
   cross-referencing, without re-uploading everything as images each time.
3. Cuts each PDF into page ranges (`PARTS_PER_FILE` in `src/pipeline.py`,
   currently 2) and, for each range, asks for a table of contents first,
   then one detailed, fully-bolded explanation **per section**, then a
   closing glossary - inside one chat session per range. Topic numbers keep
   counting across ranges, and the glossaries are merged. This is the
   fix for the "one summary is too short / misses material" problem: each
   section gets its own dedicated response instead of being squeezed into a
   single reply.
4. Optionally (`--with-tests`) finds a question from the course's past exam
   papers that tests that unit, and writes it up with a full worked
   solution as a practice page at the end of the unit.
5. Merges every unit into one Markdown document (cover page + table of
   contents, then one section per unit, each starting on a new page) and
   renders it to a styled, right-to-left **Hebrew** PDF with a handwritten
   look (Playpen Sans Hebrew, notebook-ruled background). Claude is
   instructed to write in Hebrew but keep technical terms/model names/
   acronyms in their original English form inline, matching normal academic
   convention (e.g. "אלגוריתם ה-BERT").

The rendered PDF carries the chapter's name in small type at the top of
every page, and the contents list on the cover is clickable - each entry
jumps straight to that chapter.

Results are cached per-unit under `<data folder>/<course>/cache/` (`output/` from source), keyed by the
unit's source filenames + modified-times, so re-running after editing one
config or adding one new lecture doesn't re-call the API for units that
didn't change. Use `--no-cache` to force a full re-run.

## Mac

On a Mac it's the same app as on Windows, plus a graduation-cap icon in the menu bar: the menu shows
what's running (a summary's progress, a transcription, an update) and opens any page. Closing the
window leaves the app running there; it has a Dock icon only while the window is open.

```
./macos_app/build.sh            # sets it up and installs /Applications/Course Summarizer.app
```

The bundle holds only Python itself (as its main program: macOS shows a menu bar icon only for the
program it launched, so a script that starts a Python elsewhere would get no icon). It runs `app.py`
from the app's own clone of the repo in
`~/Library/Application Support/CourseSummarizer/repo`, with a Python env next to it (`uv` if
installed, else `python3 -m venv`). Settings, caches and the cost log live in `output/` there.
Updates come from master: when something new is merged, the Mac app pulls it and restarts as soon
as no summary or transcription is running, then says what changed (Settings > Updates can switch that
to asking first; on Windows and in a source checkout it's the other way round: off unless turned on).
The bundle itself doesn't change on an update, so macOS keeps treating it as the same app. The API key
is kept in the login Keychain, saved and read through `/usr/bin/security`, so no version of the app
gets a password prompt for it, while other apps still have to ask before reading it.
PowerPoint lectures are converted with Keynote, PowerPoint for Mac or
LibreOffice, whichever is installed.

## Run from source

Windows:
```
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py              # the app (or double-click Course Summarizer.bat)
python main.py --help      # the command line
```

macOS / Linux: the same with `python3.12 -m venv .venv` and
`source .venv/bin/activate`.

Put your Anthropic API key in `.env` as `ANTHROPIC_API_KEY=...` (see
`.env.example`), or save it in the app's Settings. Create the key and buy prepaid
credits (minimum $5) at https://console.anthropic.com - Settings > Billing.
From source, settings, caches and logs stay in the repo's `output/` folder (which git ignores).

Updating from source: the app checks `master` the same way, and **Update now** runs
`git pull --ff-only origin master` and `pip install -r requirements.txt`, then restarts. It only
does this on the `master` branch; on another branch, pull yourself.

To build the installer: `powershell -ExecutionPolicy Bypass -File packaging\build.ps1`
(needs Inno Setup 6: `winget install JRSoftware.InnoSetup`). It writes
`dist\CourseSummarizer-Setup-<version>.exe`, stamped with the commit it was built from
(`src/_build.py`, which git ignores). Pushing a tag like `v1.0.1` (matching
`__version__` in `src/__init__.py`) builds it on GitHub and attaches it to a release; every push
to `master` also rebuilds the rolling `master-latest` pre-release (`.github/workflows/master.yml`),
which the app updates from.

## Usage

### Option A: point at a course folder (no config file needed)

If a course folder has a `Lectures` subfolder and/or an `Exercises` subfolder
(matching is case-insensitive and also accepts "Exrecises", "Tutorials",
and Hebrew names: `הרצאות`/`שקפים` for lectures, `תרגולים`/`תרגילים` for exercises),
just run:

```
python main.py --course-dir "../NLP"
```

Every PDF found becomes its own unit, named after the file, in natural
filename order (`L2` sorts before `L10`). Course name and output folder are
taken from the directory name. To exclude a PDF (e.g. a duplicate/merged
file you don't want double-processed), rename it with a leading underscore,
e.g. `_exrecises.pdf` - the scanner skips those.

PowerPoint lectures (`.pptx`, `.ppt`) work too: each is turned into a PDF once,
with PowerPoint if it's installed, else LibreOffice, and reused until the deck
changes. A PDF with the same name wins over the deck.

A long course can be summarized in parts, then put together:

```
python main.py --course-dir "../NLP" --lectures 1-4   # -> NLP_summary_L1-4.pdf
python main.py --course-dir "../NLP" --lectures 5-    # lecture 5 to the end -> NLP_summary_L5-12.pdf
python main.py --course-dir "../NLP" --combine        # -> NLP_summary.pdf, from what's summarized
```

`--combine` makes no Claude calls: it builds the whole course from the saved
results, brings along the highlights made in the part PDFs, and leaves out
(and names) lectures not summarized yet. In the app, these are the Lectures
box and the Combine into one PDF button.

New lectures or chapters can also be added to a summary PDF made earlier, including one someone else
made with the app and sent you (its lectures needn't be saved on your computer):

```
python main.py --course-dir "../NLP" --lectures 8-9 --add-to "NLP_summary_L1-7.pdf"
python main.py --book "book.pdf" --chapters 8-9 --add-to "book_summary.pdf"
```

The PDF's pages, with your highlights and notes, stay exactly as they are. The new ones go in before
the back cover, their entries are added to the cover's table of contents (continuing its numbering, on
another cover page if it's full), and the page numbers carry on. The PDF as it was is kept in the
course's output folder as `<name>_before_adding.pdf`. A PDF exported from an app like GoodNotes, with the notes
written into it, loses its links: then the summary it came from (the app's PDF with the same number of pages,
next to it or in the course folder) is used to find its layout, and its links are put back. Without it,
the layout is read from the pages themselves (the cover's entries and each chapter's title), and the contents
links are put back from those. The chapter names in such a PDF usually can't be read, so make sure the lectures
you add aren't in it already. In the app: Options → Add to an existing summary.

### Option B: hand-written YAML config

Use this if you want multiple lectures grouped into one unit, custom unit
names, or a non-standard folder layout. Copy `courses/data_science.yaml` as
a template, point `lectures_dir` / `exercises_dir` at the course's real
folders, and list which lecture files belong to which `unit`.

Helper to list PDFs in a folder (paste the output into a unit's
`lecture_files:`):
```
python main.py --list-pdfs "../NLP/Lectures"
```

Then run:
```
python main.py --course courses/data_science.yaml
```

### Option C: chapters of a textbook (book mode)

For a book that isn't a course folder, pick chapters by number and,
optionally, an assignment to focus on:
```
python main.py --book "path/to/book.pdf" --chapters 1-5 --focus "path/to/ex1.pdf"
```

- `--chapters` takes `1-5`, `3`, or `1,3-4`. Chapters are found from the
  PDF's bookmarks (a book with parts uses the chapters inside them), and
  each one is cut out once into `output/<book>/cache/chapters/`.
- The summary is shorter than a regular run (about one page per 4-5 book
  pages), each chapter is one chat, and no full-course digest is sent.
- `--focus` sends the assignment's text along: topics it relies on get
  depth and worked examples, the rest stays brief, and its own questions
  are never solved.

The PDF is written to `output/<book>/<book>_ch1-5_summary.pdf` and copied
next to the book.

Output PDF lands in `output/<course_name>/<course_name>_summary.pdf`
for options A and B.

Flags:
- `--no-cache` - re-call Claude for every unit even if cached.
- `--with-exercises` - also summarize exercise/tutorial units. By default
  only the lecture units are summarized.
- `--with-tests` - after each chapter, add a practice page holding one
  question from the course's past exams that tests that chapter, a full
  worked solution, and a short "what this is really testing" list. Off by
  default.

  The exam papers are found automatically: any folder in the course
  directory named `מבחנים`, `בחינות`, `tests`, or `exams` (case-insensitive),
  or an explicit `exams_dir:` in a YAML config. If the flag is passed but
  no such folder exists, the run just carries on without exam pages. When
  the exams contain nothing relevant to a given chapter, that chapter
  simply gets no practice page rather than an invented question.

  Cost note: the exam papers are sent with every chapter's request, so a
  large exam archive is the dominant cost of this flag - roughly 258 tokens
  per exam page, per chapter (17 papers / 418 pages across 19 chapters
  works out to about **$1.20** on top of the normal run). Exam pages are
  cached separately from the chapter summaries, so turning the flag on
  later doesn't re-summarize anything, and tweaking `EXAM_PROMPT` only
  invalidates the practice pages.

## Transcribing lecture recordings

The app has two pages, **Summarize** and **Transcribe**. Both use the
courses folder shown at the top right, and each keeps its own course. On the
Transcribe page, pick a course from the list. It lists every `.mp4` in the course, whatever its
name, that has no `.srt` of the same name beside it (or the `.m4a` or `.mp3`,
e.g. a phone recording, when there's no video),
makes an mp3 of each with ffmpeg unless there is one already, runs a
Hebrew Whisper job on your Slurm GPU cluster (one GPU job per lecture, 3 at
a time) and brings back the `.srt` next to the
video and the `.txt` into the `Transcripts` folder beside it, where the
summarizer picks it up. An existing `.txt` there is kept. Needs the
one-time cluster setup below (and, from source, `pip install -r requirements.txt`,
which brings ffmpeg).

### Setting up your cluster

The transcription runs on any Slurm cluster you can reach with ssh, that
has GPUs and conda. The code that runs there is in [`cluster/`](cluster/).

1. **Log in with an ssh key instead of your password.** The app never asks
   for or stores a password, so swap it for a key once. In PowerShell
   (connect the cluster's VPN first if it needs one; replace `USER` and
   `ADDRESS` with your username and the cluster's login address):

   ```powershell
   ssh-keygen -t ed25519
   ```
   Press Enter at each question: the default file and no passphrase. Then copy
   the key to the cluster (this asks for your password one last time):
   ```powershell
   type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh USER@ADDRESS "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
   ```
   Now `ssh USER@ADDRESS` should log in without a password. (A cluster that
   demands a password or a one-time code on every login can't be used.)
   Optionally, a `Host` alias in `~/.ssh/config` can hold the address, user,
   port and key, and then the alias is all the app needs.
2. In the app, open **Settings** (or **Cluster settings** on the Transcribe page) and,
   under **Transcription cluster**, fill in:

   | Field | What to enter |
   |---|---|
   | Host | The login address (or your alias) |
   | User | Your username on the cluster (empty if the alias sets it) |
   | Key file | Empty: ssh finds `id_ed25519` itself. Browse to a key only if it's somewhere else. |
   | Cluster folder, Audio folder | Keep `transcription` and `audio` (under your home folder) |
   | Partition | Empty for the cluster's default; `sinfo -s` on the cluster lists them |
   | Preferred GPU, Fallback GPU | Empty takes any GPU; `sinfo -o "%P %G"` lists the types, e.g. `rtx_3090`. The fallback is used when the preferred one isn't free within a minute. |
   | Excluded nodes | Empty; add a node if jobs keep dying on it at once |
   | Conda env | Empty for `~/.conda/envs/whisper` |
3. Press **Set up cluster…**. It uploads `cluster/` into the cluster folder
   and runs `setup.sh` there, which makes the Python env (loading a conda
   module if the cluster has one) and downloads the ivrit.ai Whisper model
   (~3 GB). The first time takes 10-30 minutes; the app shows its
   progress, and the setup keeps going on the cluster if you close it. Press
   it again after updating the app to bring the cluster's scripts up to date
   (quick once the env and model are there). When it finishes, it tests the connection and saves the settings.

**Test connection** checks the folder, the scripts and Slurm. To do the setup
by hand instead, copy `cluster/` to the cluster and run `bash setup.sh` in it.

The settings are saved only on your computer, in `app_settings.json` in the app's
data folder (`output/` from source, which git ignores), so nothing about your
cluster ends up in the repo.

Recordings are named for the order they were given in: `L1.mp4` is the
first lecture, `L2.mp4` the second. The summarizer gives each transcript to
the slide deck with the same number. A lecture recorded in two parts can be
`L4.1.mp4` and `L4.2.mp4`: both transcripts go to the L4 deck. When a recording doesn't line up with
the decks, rename its transcript by hand for the decks it covers: `L1-2.txt`
is attached to both the L1 and L2 decks, and `L1,3.txt` to L1 and L3 (the
`.srt` keeps the recording's name, so the transcriber won't redo it). Each deck then
takes only the passages about its own slides, and a deck covered by two
recordings (`L1-2` and `L2-3`) gets both. A shared transcript is sent with
every deck it covers, so it costs that much more.

If the connection (or VPN) drops, the app keeps retrying for 30 minutes. After that, or
after Stop, press Transcribe again and each lecture picks up where it left off: a
half-done upload continues from the bytes already on the cluster, and a job
that was already submitted keeps running on its own and isn't submitted
again. Only the results are downloaded.

## Cost

The Windows app's **Costs** page reads `usage_log.jsonl` in the data folder (one line per run) and
shows what you've spent: totals, a chart of cost per course, and for each course its runs with
their tokens and the cost of each chapter, plus buttons to open the last summary or its folder.
While a summary runs, the Summarize page shows the cost so far, and the "Summary ready"
notification says what it cost. These are estimates from Claude's list prices; the Anthropic
Console's usage page has the exact bill.

The default model is `claude-haiku-5-5` ($0.10 / 1M input tokens and
$0.50 / 1M output tokens for prompts up to 100K tokens; $0.50 / $2.50
beyond that); set `model:` in the course YAML to use another. The model is
part of the cache key, so switching models regenerates every unit.

The dominant cost driver is the full-course text digest (50-60K tokens for
a typical course), which is resent as conversation history on *every* API
call within a chat. Each request turns on prompt caching, so after the first
call of a chat the digest and PDFs are read from cache at a fraction of the
input price. Haiku 5.5 thinks by default (billed as output tokens). No full
run has been measured on Claude yet - check the usage page in the Anthropic
Console after the first unit. Rerunning with the cache warm (no source
changes) costs nothing.

To cut cost, raise `SECTION_BATCH_SIZE` in `src/pipeline.py` (currently 4
topics/call) or set `PARTS_PER_FILE` back to 1 - fewer, larger calls means
fewer times the digest gets resent, which is where most of the cost comes
from. A single lecture with
~20 topics can mean ~9 sequential API calls and take 10-15 minutes
wall-clock - that's expected, not a hang.

Cached results are keyed by source files *and* a prompt version string, so
changing the language/formatting rules in `src/prompts.py` (bump
`PROMPT_VERSION`) automatically invalidates old cached results instead of
silently reusing stale output.

## Fonts

`assets/fonts/PlaypenSansHebrew.ttf` (OFL-licensed, from Google Fonts) is
embedded directly - it's the only font used, for both Hebrew and any inline
English/Latin terms, so mixed-language lines render consistently.

## Adding a new course

Just run `python main.py --course-dir "path/to/the/course/folder"` (see
Option A above) - no config file needed as long as the folder has a
Lectures/Exercises-style subfolder layout. Fall back to a YAML config
(Option B) only if you need custom unit grouping or a non-standard layout.
