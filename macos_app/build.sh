#!/bin/zsh
# Builds "Course Summarizer.app" for the Mac and installs it in /Applications.
#   ./macos_app/build.sh               build + install (sets up the app's clone and Python env if missing)
#   ./macos_app/build.sh --no-install  build only, into macos_app/build/
#
# The app is the shared Qt interface (app.py, the same as on Windows) with a menu bar icon. It runs
# app.py from the app's own clone of the repo in ~/Library/Application Support/CourseSummarizer/repo,
# with the Python env next to it. Updates (Settings > Updates) pull master into that clone, so the
# bundle itself rarely changes, and macOS keeps treating it as the same app.
#
# The bundle's main program is a copy of the env's Python, signed with the bundle: macOS only shows a
# menu bar icon for the program it launched, so it can't be a script that hands over to a Python
# elsewhere. Python's standard library is copied in too (Contents/lib), so the bundle doesn't depend on
# where uv keeps its Pythons and works wherever it's moved. Resources/boot/sitecustomize.py, copied
# into that library, makes this Python start app.py (see there).
set -e
HERE="${0:A:h}"; ROOT="${HERE:h}"
SUPPORT="$HOME/Library/Application Support/CourseSummarizer"
VENV="$SUPPORT/venv"
INSTALLED="/Applications/Course Summarizer.app"
BUILD="$HERE/build"; APP="$BUILD/Course Summarizer.app"

if [[ "$1" != "--no-install" ]]; then
  echo "• the app's copy of the project"
  if [[ ! -d "$SUPPORT/repo/.git" ]]; then
    git clone -q https://github.com/Eliya88/course_summarizer.git "$SUPPORT/repo"
  fi
  echo "• Python env"
  zsh "$HERE/Resources/setup_env.sh" "$SUPPORT" "$SUPPORT/repo/requirements.txt"
fi
[[ -x "$VENV/bin/python" ]] || { echo "Error: no Python env in $VENV yet: run build.sh without --no-install once"; exit 1; }
PYTHON=$(readlink -f "$VENV/bin/python")
SITE=("$VENV"/lib/python3.*/site-packages(N))
[[ -n "${SITE[1]}" ]] || { echo "Error: no site-packages in $VENV"; exit 1; }

echo "• bundle"
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$APP/Contents/lib"
cp "$HERE/Info.plist" "$APP/Contents/"
cp "$ROOT/assets/icon/app.icns" "$APP/Contents/Resources/AppIcon.icns"
cp "$PYTHON" "$APP/Contents/MacOS/CourseSummarizer"
# Python finds this library next to its own program (Contents/MacOS/../lib), so it needs no PYTHONHOME.
STDLIB="${PYTHON:h:h}/lib/${SITE[1]:h:t}"
rsync -a --exclude __pycache__ --exclude site-packages --exclude test --exclude idlelib --exclude tkinter \
      --exclude turtledemo --exclude ensurepip "$STDLIB" "$APP/Contents/lib/"
mkdir -p "$APP/Contents/lib/${SITE[1]:h:t}/site-packages"
cp "$HERE/Resources/boot/sitecustomize.py" "$APP/Contents/lib/${SITE[1]:h:t}/site-packages/"
find "$APP/Contents/lib" -name "*.so" -exec codesign --force --sign - {} + >/dev/null 2>&1
# macOS starts the app with no arguments: the flag tells sitecustomize to run app.py, and the env's
# packages come from PYTHONPATH (also for main.py, which the app runs with this same Python).
PB=/usr/libexec/PlistBuddy
$PB -c "Add :LSEnvironment dict" \
    -c "Add :LSEnvironment:PYTHONPATH string ${SITE[1]}" \
    -c "Add :LSEnvironment:COURSE_SUMMARIZER_BOOT string 1" \
    -c "Add :LSEnvironment:PYTHONDONTWRITEBYTECODE string 1" "$APP/Contents/Info.plist"
codesign --force --sign - "$APP"
codesign --verify "$APP"

[[ "$1" == "--no-install" ]] && { echo "Built: $APP"; exit 0; }

echo "• installing"
pkill -x CourseSummarizer 2>/dev/null || true
pkill -f "Course Summarizer.app/Contents/MacOS/" 2>/dev/null || true
sleep 1
rm -rf "$INSTALLED.new"
ditto "$APP" "$INSTALLED.new"
rm -rf "$INSTALLED"
mv "$INSTALLED.new" "$INSTALLED"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$INSTALLED"
echo "Installed: $INSTALLED"
open "$INSTALLED"
