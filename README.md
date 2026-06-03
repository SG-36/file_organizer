# File Organizer

Organize files on macOS with Claude: extract text from PDFs, Word docs, and images, classify into your folder taxonomy, rename, and move — with dry-run previews, undo, and optional Finder Quick Actions.

**You stay in control:** nothing moves until you confirm (unless you pass `--yes`). Moves are logged so you can undo.

## Features

- **Classification** — Claude reads content, filename, and dates to pick a destination folder
- **Taxonomy** — YAML config for top-level categories, college semesters/classes, and custom rules
- **Learned categories** — approve a new folder once; it is saved to `taxonomy.learned.yaml`
- **Disk discovery** — optional scan of existing folders under `~/Documents`
- **Single files** — extract, rename, move one file at a time
- **Whole folders** — move a directory intact (contents stay together)
- **Batch scan** — `--scan ~/Downloads` for many files by age
- **Dry-run by default** — preview before `--execute`
- **Undo** — restore the last move(s) from a JSONL log
- **Finder Quick Action** — right-click organize in Finder (see [Finder Quick Action](#finder-quick-action-macos) below)

## Requirements

- macOS (tested on recent versions)
- Python 3.11+
- [Anthropic API key](https://console.anthropic.com/)
- [Tesseract](https://github.com/tesseract-ocr/tesseract) for OCR on images/scans (`brew install tesseract`)

## Quick start

```bash
# Standalone repo, or inside a monorepo:
#   git clone https://github.com/SG-36/my-projects.git
#   cd my-projects/file_organizer

git clone https://github.com/YOUR_USER/file_organizer.git
cd file_organizer

chmod +x scripts/setup.sh scripts/finder_organize.sh
./scripts/setup.sh
```

Then edit your local config (these files are **not** committed to git):

```bash
# API key
nano .env

# Your folder structure and categories
nano taxonomy.yaml   # created from taxonomy.example.yaml if missing
```

Preview a file:

```bash
source .venv/bin/activate
python cli.py ~/Downloads/some-document.pdf
```

Move for real:

```bash
python cli.py ~/Downloads/some-document.pdf --execute
```

## Finder Quick Action (macOS)

Use this to organize files or folders from Finder’s right-click menu (with a confirmation dialog).

### Prerequisites

Finish [Quick start](#quick-start) first: `.venv`, `.env` with `ANTHROPIC_API_KEY`, and `taxonomy.yaml` must exist.

Make the wrapper executable (included in setup above):

```bash
chmod +x scripts/finder_organize.sh
```

### Create the Quick Action in Automator

1. Open **Automator** (Spotlight → “Automator”).
2. **File → New** → choose **Quick Action** → Continue.
3. At the top of the workflow:
   - **Workflow receives current:** `files or folders`
   - **in:** `Finder`
4. In the action library, search for **Run Shell Script** and drag it into the workflow.
5. Configure the shell script action:
   - **Shell:** `/bin/bash`
   - **Pass input:** `as arguments`
6. Paste this in the script box — **use your real project path** (where `cli.py` and `.venv` live):

   ```bash
   /Users/YOU/path/to/file_organizer/scripts/finder_organize.sh "$@"
   ```

   Examples:
   - Standalone clone: `~/Projects/file_organizer/scripts/finder_organize.sh`
   - Monorepo: `~/my-projects/file_organizer/scripts/finder_organize.sh`

7. **File → Save**, name it e.g. **Organize with File Organizer**.

### Use it

1. In Finder, select one or more **files or folders**.
2. Right-click → **Quick Actions** → **Organize with File Organizer** (or the name you saved).
3. A dialog shows the suggested destination — **Move**, **Custom** (type a path under your Documents root), or **Cancel**.
4. A notification appears when the move finishes.

This runs with `--execute --dialog --notify` (real moves, not dry-run). To preview from the terminal instead, use `python cli.py` without `--execute`.

### Troubleshooting

| Problem | Fix |
|---------|-----|
| “API key is not set” | Add `ANTHROPIC_API_KEY=...` to `.env` in the project root |
| “Operation not permitted” / script won’t run | `chmod +x scripts/finder_organize.sh`; check the path in Automator is absolute |
| “No taxonomy file found” | `cp taxonomy.example.yaml taxonomy.yaml` in the project root |
| Quick Action missing from menu | System Settings → **Privacy & Security** → **Extensions** → ensure Automator is allowed; log out/in if needed |
| Wrong Python / import errors | Path in Automator must point at the folder that contains `.venv` and `cli.py` |

More detail: [docs/FINDER_QUICK_ACTION.md](docs/FINDER_QUICK_ACTION.md).

## What gets committed vs. what stays local

| File | In git? | Purpose |
|------|---------|---------|
| `taxonomy.example.yaml` | Yes | Template for new users |
| `taxonomy.yaml` | **No** (gitignored) | **Your** categories and college list |
| `taxonomy.learned.yaml` | **No** | Categories you approved at runtime |
| `.env` | **No** | Your API key |
| `.env.example` | Yes | Template for `.env` |

After cloning, you keep using `taxonomy.yaml` and `.env` on your machine. Pushing to GitHub does not overwrite them.

If you already have a personal `taxonomy.yaml`, setup leaves it unchanged.

## CLI usage

### Single file

```bash
python cli.py FILE                    # preview
python cli.py FILE --execute          # confirm each move
python cli.py FILE --execute --yes      # no prompts
```

### Whole folder (move intact)

```bash
python cli.py ~/Downloads/TaxForms --execute
```

The folder name is preserved; Claude picks the parent category (e.g. `Tax/TaxForms/`).

### Many files inside a folder

```bash
python cli.py --scan ~/Downloads --since 2y
python cli.py --scan ~/Downloads --since 90d --max-files 50 --execute --yes
```

### Undo

```bash
python cli.py --undo
python cli.py --undo --undo-count 3
```

### Overrides

```bash
python cli.py FILE --execute --category "Tax" --filename "2024-w2.pdf"
python cli.py FILE --execute --to "College/Fall 2024/CS 101/midterm.pdf"
```

### Other flags

| Flag | Description |
|------|-------------|
| `--taxonomy PATH` | Use a specific taxonomy file |
| `--allow-new` | Allow new categories without extra prompt (with `--yes`) |
| `--dialog` | macOS confirmation dialog (Finder action) |
| `--notify` | Notification after each move |
| `--log PATH` | Custom move log (default: `~/.file_organizer/move_log.jsonl`) |

Run `python cli.py --help` for the full list.

## Configuring your taxonomy

Copy and edit:

```bash
cp taxonomy.example.yaml taxonomy.yaml
```

Main fields:

```yaml
root: ~/Documents              # where organized files live
scan_existing_folders: true    # treat existing leaf folders as destinations

guidance: |
  Free-text rules for Claude (optional but helpful).

college:                       # optional — remove block if unused
  base: College
  use_existing_folders: true   # empty class dirs on disk count too
  semesters:
    - name: Fall 2024
      classes:
        - CS 101 Intro to CS    # folder name uses code: CS 101

categories:
  - path: Tax
    description: >
      What belongs here — be specific; Claude uses this to classify.
```

**Precedence:** paths you define in `categories` and `college.semesters` override auto-discovered disk folders with the same path.

**Learned categories:** when Claude proposes a new path and you approve the move, it is appended to `taxonomy.learned.yaml` and the folder is created under `root`.

See `taxonomy.example.yaml` and `taxonomy.learned.example.yaml` for samples.

## Project layout

```
file_organizer/
├── cli.py                 # Command-line entry point
├── extractor.py           # PDF, DOCX, text, image OCR/vision
├── classifier.py          # Claude classification
├── file_ops.py            # Move, dry-run, undo log
├── learned_taxonomy.py    # Merge base + learned + disk categories
├── disk_categories.py     # Scan existing folders on disk
├── folder_sample.py       # Sample files inside folders for classification
├── destination_override.py
├── taxonomy.example.yaml  # Template (commit this)
├── taxonomy.yaml          # Your config (gitignored)
├── scripts/
│   ├── setup.sh           # First-time install
│   └── finder_organize.sh # Finder Quick Action wrapper
├── docs/
│   └── FINDER_QUICK_ACTION.md
└── test_*.py              # pytest suite
```

## Development

```bash
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

## How it works

1. **Extract** — text from documents; OCR (and optional vision) for images
2. **Classify** — Claude returns category, suggested filename, and reason (JSON)
3. **Confirm** — you approve, skip, or enter a custom path
4. **Move** — file or folder is moved under `taxonomy.root`; action is logged
5. **Undo** — log entry is reversed with `shutil.move`

## Costs and privacy

- Each classification calls the Anthropic API (document text is sent to Claude).
- Files are read locally; only extracted text/metadata goes to the API.
- Review [Anthropic’s data policies](https://www.anthropic.com/policies) before use on sensitive documents.

## License

MIT — see [LICENSE](LICENSE).

## Contributing

Issues and PRs welcome. Keep personal paths and API keys out of commits (`taxonomy.yaml`, `.env`, and `taxonomy.learned.yaml` are gitignored).
