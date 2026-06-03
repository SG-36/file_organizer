#!/bin/bash
# First-time setup for File Organizer (macOS).
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_ROOT"

echo "==> Creating virtual environment"
python3 -m venv .venv
# shellcheck source=/dev/null
source .venv/bin/activate

echo "==> Installing Python dependencies"
pip install -q --upgrade pip
pip install -q -r requirements.txt

if ! command -v tesseract >/dev/null 2>&1; then
  echo ""
  echo "Tesseract OCR is not installed (needed for photos and scanned PDFs)."
  if command -v brew >/dev/null 2>&1; then
    read -r -p "Install with Homebrew now? [y/N] " answer
    if [[ "${answer,,}" == "y" || "${answer,,}" == "yes" ]]; then
      brew install tesseract
    fi
  else
    echo "Install tesseract manually: https://github.com/tesseract-ocr/tesseract"
  fi
fi

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo ""
  echo "Created .env — add your ANTHROPIC_API_KEY before running the CLI."
fi

if [[ ! -f taxonomy.yaml ]]; then
  cp taxonomy.example.yaml taxonomy.yaml
  echo "Created taxonomy.yaml — edit categories and college classes for your folders."
else
  echo "taxonomy.yaml already exists — left unchanged."
fi

echo ""
echo "Setup complete. Next steps:"
echo "  source .venv/bin/activate"
echo "  # edit .env and taxonomy.yaml"
echo "  python cli.py ~/Downloads/some-file.pdf    # dry-run preview"
