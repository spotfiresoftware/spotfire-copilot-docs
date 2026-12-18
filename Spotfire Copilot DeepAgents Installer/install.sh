#!/usr/bin/env bash
# Spotfire Copilot DeepAgents installer for Linux / macOS.
# Thin wrapper: the installer logic lives in deepagents_installer/ (shared with install.ps1).
#
#   ./install.sh                  validate deepagents.env / platform.env and deploy
#   ./install.sh --interactive    guided questionnaire, then deploy
#   ./install.sh --help           all options
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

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

export PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}"
exec "$PYTHON" -m deepagents_installer "$@"
