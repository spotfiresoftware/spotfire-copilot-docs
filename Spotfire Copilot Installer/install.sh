#!/usr/bin/env bash
# Spotfire Copilot installer for Linux / macOS.
# Thin wrapper: the installer logic lives in copilot_installer/ (shared with install.ps1).
#
#   ./install.sh                  validate copilot.env / platform.env and deploy
#   ./install.sh --interactive    guided questionnaire, then deploy
#   ./install.sh --help           all options
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"

find_python() {
  local candidate
  for candidate in python3.13 python3.12 python3.11 python3.10 python3.9 python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 &&
       "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

PYTHON="$(find_python)" || {
  echo "ERROR: Python 3.9 or later is required. Install python3 and re-run." >&2
  exit 1
}

RUN_PY="$VENV_DIR/bin/python"
if [[ ! -x "$RUN_PY" ]]; then
  if ! "$PYTHON" -m venv "$VENV_DIR" >/dev/null 2>&1; then
    rm -rf "$VENV_DIR"
    if "$PYTHON" -c 'import bcrypt' 2>/dev/null; then
      RUN_PY="$PYTHON"
    else
      echo "ERROR: could not create a Python virtual environment." >&2
      echo "       Debian/Ubuntu: sudo apt install python3-venv   (or install the 'bcrypt' module for $PYTHON)" >&2
      exit 1
    fi
  fi
fi

if ! "$RUN_PY" -c 'import bcrypt' 2>/dev/null; then
  echo "Installing installer dependency (bcrypt) ..."
  # Old bundled pip versions miss current bcrypt wheels and fall back to a Rust source build.
  "$RUN_PY" -m pip install --quiet --disable-pip-version-check --upgrade pip >/dev/null 2>&1 || true
  "$RUN_PY" -m pip install --quiet --disable-pip-version-check --prefer-binary -r "$SCRIPT_DIR/requirements.txt" || {
    echo "ERROR: could not install bcrypt. Install it manually: $RUN_PY -m pip install bcrypt" >&2
    exit 1
  }
fi

export PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}"
exec "$RUN_PY" -m copilot_installer "$@"
