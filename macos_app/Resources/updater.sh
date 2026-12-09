#!/bin/zsh
# The macOS app's "Update" button: brings the app up to date with the shared master on GitHub.
#
#   updater.sh check <built commit>   is there something newer on master? (lists the new commits)
#   updater.sh apply                  pull master, update the Python env, rebuild, swap the app, relaunch
#
# The app keeps its own clone of the repo in ~/Library/Application Support/CourseSummarizer/repo and
# builds from it (macos_app/build.sh), so an update needs no release: whatever is merged into master
# is what you get. The app reads the "@@TAG@@ ..." lines; everything else is log.
#   CS_UPDATE_URL, CS_UPDATE_BRANCH, CS_UPDATE_REPO, CS_UPDATE_APP override the remote, branch,
#   local clone and installed app (for testing without touching GitHub or /Applications).
set -e
SUPPORT="$HOME/Library/Application Support/CourseSummarizer"
REPO="${CS_UPDATE_REPO:-$SUPPORT/repo}"
URL="${CS_UPDATE_URL:-https://github.com/Eliya88/course_summarizer.git}"
BRANCH="${CS_UPDATE_BRANCH:-master}"
APP="${CS_UPDATE_APP:-/Applications/Course Summarizer.app}"
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin"
export GIT_TERMINAL_PROMPT=0   # never wait on a password prompt nobody sees

step() { echo "@@STEP@@ $1"; }

ensure_repo() {
  if [ ! -d "$REPO/.git" ]; then
    step "מוריד את הפרויקט מגיטהאב (פעם ראשונה)"
    rm -rf "$REPO"
    git clone -q --branch "$BRANCH" "$URL" "$REPO"
  fi
  git -C "$REPO" remote set-url origin "$URL"
}

case "$1" in
check)
  built="$2"
  ensure_repo
  git -C "$REPO" fetch -q origin "$BRANCH"
  remote=$(git -C "$REPO" rev-parse "origin/$BRANCH")
  echo "@@REMOTE@@ $remote"
  # A build from a commit this clone hasn't seen (e.g. a branch, before it's merged): fetch that commit.
  # If GitHub doesn't have it either, it's a local build: never offer to "update" away from it,
  # since that could be a step back.
  if [ -n "$built" ] && ! git -C "$REPO" cat-file -e "$built^{commit}" 2>/dev/null; then
    git -C "$REPO" fetch -q origin "$built" 2>/dev/null || true
    if ! git -C "$REPO" cat-file -e "$built^{commit}" 2>/dev/null; then
      echo "@@LOCAL@@"
      exit 0
    fi
  fi
  # Up to date when the build already has master's commit (it may even be ahead of it,
  # e.g. built from a branch that isn't merged yet).
  if [ -n "$built" ] && git -C "$REPO" cat-file -e "$built^{commit}" 2>/dev/null \
     && git -C "$REPO" merge-base --is-ancestor "$remote" "$built"; then
    echo "@@UPTODATE@@"
    exit 0
  fi
  if [ -n "$built" ] && git -C "$REPO" cat-file -e "$built^{commit}" 2>/dev/null; then
    range=("$built..origin/$BRANCH")
  else
    range=(-n 15 "origin/$BRANCH")   # a build we can't place: show the latest changes
  fi
  git -C "$REPO" log --no-merges --format='@@COMMIT@@ %h|%an|%ar|%s' "${range[@]}" | head -n 50
  ;;

apply)
  ensure_repo
  step "מוריד את השינויים מגיטהאב"
  git -C "$REPO" fetch -q origin "$BRANCH"
  git -C "$REPO" checkout -q -B "$BRANCH" "origin/$BRANCH"
  git -C "$REPO" reset -q --hard "origin/$BRANCH"   # the app's own clone: nobody edits it by hand

  step "מעדכן את ספריות Python"
  zsh "$REPO/macos_app/Resources/setup_env.sh" "$SUPPORT" "$REPO/requirements.txt"

  step "בונה את האפליקציה"
  zsh "$REPO/macos_app/build.sh" --no-install
  new="$REPO/macos_app/build/Course Summarizer.app"
  [ -x "$new/Contents/MacOS/CourseSummarizer" ] || { echo "Error: the build made no app"; exit 1; }

  step "מתקין ופותח מחדש"
  # The app is about to be replaced and restarted, so the swap runs on its own, detached from it.
  # The new copy goes in beside the old one first: if anything fails, the old app is still there.
  cat > "$SUPPORT/install_update.sh" <<EOF
#!/bin/zsh
sleep 1
[ -z "$CS_UPDATE_APP" ] && pkill -x CourseSummarizer
sleep 1
rm -rf "$APP.new"
ditto "$new" "$APP.new" && rm -rf "$APP" && mv "$APP.new" "$APP"
[ -z "$CS_UPDATE_APP" ] && open "$APP"
EOF
  nohup /bin/zsh "$SUPPORT/install_update.sh" > "$SUPPORT/install_update.log" 2>&1 &
  echo "@@DONE@@"
  ;;

*)
  echo "usage: updater.sh check <built commit> | apply"; exit 2 ;;
esac
