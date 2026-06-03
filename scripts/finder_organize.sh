#!/bin/bash
# Finder Quick Action entry point — classify selected files and confirm via macOS dialog.
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_ROOT"

# shellcheck source=/dev/null
source "$PROJECT_ROOT/.venv/bin/activate"

# Optional: store ANTHROPIC_API_KEY in project .env (do not commit .env)
if [[ -f "$PROJECT_ROOT/.env" ]]; then
  set -a
  # shellcheck source=/dev/null
  source "$PROJECT_ROOT/.env"
  set +a
fi

if [[ -z "${ANTHROPIC_API_KEY:-}" ]]; then
  osascript -e 'display dialog "ANTHROPIC_API_KEY is not set. Add it to your shell profile or to file_organizer/.env" with title "File Organizer" buttons {"OK"} default button "OK" with icon stop'
  exit 1
fi

if [[ $# -eq 0 ]]; then
  osascript -e 'display dialog "No files selected in Finder." with title "File Organizer" buttons {"OK"} default button "OK"'
  exit 1
fi

exec python "$PROJECT_ROOT/cli.py" "$@" --execute --dialog --notify
