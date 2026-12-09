#!/usr/bin/env bash
# Builds dist/CourseSummarizer-<version>-mac.dmg on a Mac: PyInstaller makes Course Summarizer.app, hdiutil the
# disk image (the app beside a link to Applications, to drag it onto).
# Run from anywhere:  bash packaging/build_mac.sh   (uses .venv/bin/python when there is one)
set -euo pipefail
cd "$(dirname "$0")/.."

python=.venv/bin/python
[ -x "$python" ] || python=python3
"$python" -m pip install --quiet -r requirements-build.txt

version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' src/__init__.py)
echo "Building Course Summarizer $version"

"$python" -m PyInstaller packaging/course_summarizer.spec --noconfirm --clean --distpath build/dist --workpath build/work
app="build/dist/Course Summarizer.app"
"$app/Contents/MacOS/course-summarizer-cli" --help > /dev/null || { echo "the built course-summarizer-cli doesn't start"; exit 1; }

stage=build/dmg
rm -rf "$stage" && mkdir -p "$stage" dist
ditto "$app" "$stage/Course Summarizer.app"
ln -s /Applications "$stage/Applications"
dmg="dist/CourseSummarizer-$version-mac.dmg"
rm -f "$dmg"
hdiutil create -volname "Course Summarizer" -srcfolder "$stage" -format UDZO "$dmg"
ls -lh "$dmg"
