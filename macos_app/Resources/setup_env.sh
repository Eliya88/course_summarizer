#!/bin/zsh
# Creates the app's private Python env. Args: <support dir> <requirements.txt>
set -e
SUPPORT="$1"; REQ="$2"; VENV="$SUPPORT/venv"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.cargo/bin:/usr/bin:/bin:$PATH"
mkdir -p "$SUPPORT"
if command -v uv >/dev/null 2>&1; then
  echo "Using uv: $(command -v uv)"
  uv venv --allow-existing --python 3.12 "$VENV" || uv venv --allow-existing "$VENV"
  grep -v -i "^pyside6" "$REQ" > "$SUPPORT/requirements-mac.txt"
  VIRTUAL_ENV="$VENV" uv pip install -r "$SUPPORT/requirements-mac.txt"
else
  PY=""
  for c in python3.13 python3.12 python3.11 python3; do
    if command -v $c >/dev/null 2>&1 && $c -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'; then PY=$(command -v $c); break; fi
  done
  [ -z "$PY" ] && { echo "Error: no Python 3.10+ found. Install it with: brew install python@3.12"; exit 1; }
  echo "Using $PY"
  "$PY" -m venv "$VENV"
  "$VENV/bin/python" -m pip install --upgrade pip
  grep -v -i "^pyside6" "$REQ" > "$SUPPORT/requirements-mac.txt"
  "$VENV/bin/python" -m pip install -r "$SUPPORT/requirements-mac.txt"
fi
echo "Environment ready."
