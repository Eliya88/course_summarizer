#!/bin/zsh
# Builds "Course Summarizer.app" for the Mac and installs it in /Applications.
#   ./macos_app/build.sh               build + install (sets up the app's clone and Python env if missing)
#   ./macos_app/build.sh --no-install  build only, into macos_app/build/
#
# The app is the shared Qt interface (app.py, the same as on Windows) with a menu bar icon. The bundle
# is only a launcher (Resources/launch): it runs app.py from the app's own clone of the repo in
# ~/Library/Application Support/CourseSummarizer/repo, with the Python env next to it. Updates
# (Settings > Updates) pull master into that clone, so the bundle itself rarely changes, and macOS
# keeps treating it as the same app (no repeated Keychain or notification prompts).
set -e
HERE="${0:A:h}"; ROOT="${HERE:h}"
SUPPORT="$HOME/Library/Application Support/CourseSummarizer"
BUILD="$HERE/build"; APP="$BUILD/Course Summarizer.app"

echo "• bundle"
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$HERE/Info.plist" "$APP/Contents/"
cp "$ROOT/assets/icon/app.icns" "$APP/Contents/Resources/AppIcon.icns"
cp "$HERE/Resources/launch" "$APP/Contents/MacOS/CourseSummarizer"
chmod +x "$APP/Contents/MacOS/CourseSummarizer"
ln -s "$SUPPORT/venv/bin/python" "$APP/Contents/MacOS/python"
codesign --force --sign - "$APP/Contents/MacOS/CourseSummarizer" 2>/dev/null || true
codesign --force --sign - "$APP" 2>/dev/null || true

[[ "$1" == "--no-install" ]] && { echo "Built: $APP"; exit 0; }

echo "• the app's copy of the project"
if [[ ! -d "$SUPPORT/repo/.git" ]]; then
  git clone -q https://github.com/Eliya88/course_summarizer.git "$SUPPORT/repo"
fi
echo "• Python env"
zsh "$HERE/Resources/setup_env.sh" "$SUPPORT" "$SUPPORT/repo/requirements.txt"

echo "• installing"
pkill -x CourseSummarizer 2>/dev/null || true
pkill -f "Course Summarizer.app/Contents/MacOS/python app.py" 2>/dev/null || true
sleep 1
rm -rf "/Applications/Course Summarizer.app.new"
ditto "$APP" "/Applications/Course Summarizer.app.new"
rm -rf "/Applications/Course Summarizer.app"
mv "/Applications/Course Summarizer.app.new" "/Applications/Course Summarizer.app"
echo "Installed: /Applications/Course Summarizer.app"
open "/Applications/Course Summarizer.app"
