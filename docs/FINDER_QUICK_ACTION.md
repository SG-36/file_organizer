# Finder Quick Action (macOS)

Run File Organizer on files or folders selected in Finder.

## Prerequisites

- Complete [main setup](../README.md#quick-start) (`scripts/setup.sh`, `.env`, `taxonomy.yaml`).
- `scripts/finder_organize.sh` must be executable:
  ```bash
  chmod +x scripts/finder_organize.sh
  ```

## Create the Quick Action

1. Open **Automator** → **New Document** → **Quick Action**.
2. Set **Workflow receives current** to **files or folders** in **Finder**.
3. Add action **Run Shell Script**.
4. Set **Shell** to `/bin/bash`, **Pass input** to **as arguments**.
5. Script body:
   ```bash
   /full/path/to/file_organizer/scripts/finder_organize.sh "$@"
   ```
   Replace `/full/path/to/file_organizer` with your clone path (e.g. `~/Projects/file_organizer`).
6. Save as **Organize with File Organizer** (or any name).

## Usage

Select one or more files or folders in Finder → right-click → **Quick Actions** → your action.

- Shows a macOS dialog to confirm or pick a custom destination.
- Sends a notification when the move finishes.
- Uses `--execute` (real moves, not dry-run).

## Troubleshooting

| Issue | Fix |
|--------|-----|
| API key error | Add `ANTHROPIC_API_KEY` to `file_organizer/.env` |
| Permission denied | `chmod +x scripts/finder_organize.sh` |
| Wrong Python / imports | Ensure the script path points at the project with `.venv` installed |
| No taxonomy | Create `taxonomy.yaml` from `taxonomy.example.yaml` in the project root |
