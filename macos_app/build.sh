#!/bin/zsh
# Builds "Course Summarizer.app" and installs it to /Applications.
#   ./macos_app/build.sh            build + install
#   ./macos_app/build.sh --no-install
set -e

# Command Line Tools: the macOS 27 SDK makes @State a macro whose plugin only ships with full Xcode, so build against the 26 SDK when it is present.
SDK=/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk; [[ -d $SDK ]] && SDKFLAG=(-sdk $SDK) || SDKFLAG=()
HERE="${0:A:h}"; ROOT="${HERE:h}"
BUILD="$HERE/build"; APP="$BUILD/Course Summarizer.app"
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/engine"

echo "• compiling Swift"
swiftc $SDKFLAG -O -swift-version 5 -target arm64-apple-macos14.0 \
  -o "$APP/Contents/MacOS/CourseSummarizer" "$HERE"/Sources/*.swift

echo "• icon"
ICONSET="$BUILD/AppIcon.iconset"; rm -rf "$ICONSET"; mkdir -p "$ICONSET"
swiftc $SDKFLAG -O -o "$BUILD/make_icon" "$HERE/make_icon.swift" 2>/dev/null
for s in 16 32 128 256 512; do
  "$BUILD/make_icon" "$ICONSET/icon_${s}x${s}.png" $s
  "$BUILD/make_icon" "$ICONSET/icon_${s}x${s}@2x.png" $((s*2))
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

echo "• bundling Python engine"
cp "$HERE/Info.plist" "$APP/Contents/"
cp "$HERE/Resources/setup_env.sh" "$HERE/Resources/updater.sh" "$APP/Contents/Resources/"
# Which commit this build is, so the Update button can tell what's newer on GitHub.
COMMIT=$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo "")
DIRTY=$(git -C "$ROOT" status --porcelain 2>/dev/null | grep -v '^??' | head -n 1)
/usr/libexec/PlistBuddy -c "Add :CSBuildCommit string $COMMIT" -c "Add :CSBuildDirty bool $([[ -n $DIRTY ]] && echo true || echo false)" \
  -c "Add :CSBuildDate string $(date +%Y-%m-%dT%H:%M:%S)" "$APP/Contents/Info.plist"
echo "  commit ${COMMIT:0:7}${DIRTY:+ (with local changes)}"
cp -R "$ROOT/main.py" "$ROOT/transcribe_cli.py" "$ROOT/requirements.txt" "$ROOT/src" "$ROOT/assets" "$ROOT/cluster" "$APP/Contents/Resources/engine/"
find "$APP" -name __pycache__ -type d -prune -exec rm -rf {} +

echo "• signing (ad-hoc)"
codesign --force --deep --sign - "$APP"

if [[ "$1" != "--no-install" ]]; then
  pkill -x CourseSummarizer 2>/dev/null || true
  rm -rf "/Applications/Course Summarizer.app"
  cp -R "$APP" /Applications/
  echo "Installed: /Applications/Course Summarizer.app"
  open "/Applications/Course Summarizer.app"
fi
