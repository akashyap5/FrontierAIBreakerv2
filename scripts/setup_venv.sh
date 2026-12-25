#!/usr/bin/env bash
# Create .venv with the pinned packages of requirements.lock (`make venv`). Safe to run again: it updates the packages.
# Usage: scripts/setup_venv.sh            uses the first Python on PATH that is new enough
#        PYTHON=/path/to/python scripts/setup_venv.sh
set -euo pipefail

MIN_PYTHON_MINOR=11                                # Python 3.11, the oldest version the lock file was tested on
PYTHON_CANDIDATES="python3 python3.13 python3.12 python3.11"
VENV_DIR=".venv"
LOCK_FILE="requirements.lock"

is_new_enough() {
  "$1" -c "import sys; sys.exit(sys.version_info < (3, $MIN_PYTHON_MINOR))" >/dev/null 2>&1
}

find_python() {
  local candidate
  for candidate in ${PYTHON:-$PYTHON_CANDIDATES}; do
    if is_new_enough "$candidate"; then echo "$candidate"; return; fi
  done
  echo "No Python 3.$MIN_PYTHON_MINOR or newer found (tried: ${PYTHON:-$PYTHON_CANDIDATES})." >&2
  echo "Install one from https://www.python.org/downloads/ or with 'brew install python@3.12', then run 'make venv' again." >&2
  return 1
}

check_existing_venv() {
  if [ -e "$VENV_DIR" ] && ! is_new_enough "$VENV_DIR/bin/python"; then
    echo "$VENV_DIR exists but its Python is older than 3.$MIN_PYTHON_MINOR or broken. Move it away, then run 'make venv' again." >&2
    return 1
  fi
}

cd "$(dirname "${BASH_SOURCE[0]}")/.."
check_existing_venv
if [ ! -e "$VENV_DIR" ]; then
  python_path="$(find_python)"
  "$python_path" -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/python" -m pip install --quiet --disable-pip-version-check -r "$LOCK_FILE"
"$VENV_DIR/bin/python" -m pip check
"$VENV_DIR/bin/python" -c "import orchestrator.dashboard"
echo "$VENV_DIR is ready ($("$VENV_DIR/bin/python" --version)). Next: 'make check' lists what else this machine needs."
