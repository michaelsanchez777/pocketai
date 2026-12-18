# PocketAI Notes Exporter

Downloads your recorded notes from the [Pocket public API](https://docs.heypocketai.com/docs/api) and saves them as Markdown files in a local notebook. Each note has a title, a date and time, a summary, action items and the full transcript.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env    # then paste your Pocket API key (pk_...) into .env
```

## Usage

```powershell
python -m pocket_export                       # export everything to .\PocketNotes
python -m pocket_export --since 2026-12-01    # only recordings from this date on
python -m pocket_export --out D:\Notes --force
```

| Option | Meaning |
|---|---|
| `--out DIR` | Output folder (default `POCKET_NOTES_DIR` from `.env`, else `PocketNotes`) |
| `--since / --until YYYY-MM-DD` | Date range filter (UTC dates) |
| `--limit N` | Process at most N recordings |
| `--force` | Re-download notes that have not changed |
| `--dump-raw` | Also save each recording's raw API JSON under `raw/` |
| `-v` | Verbose logging |

Runs are incremental. `state.json` records each recording's `updated_at`, so only new or changed notes are downloaded again.

## Saving to Google Drive

Install [Google Drive for Desktop](https://www.google.com/drive/download/), then set `POCKET_NOTES_DIR` in `.env` to a folder on the Drive drive. Files written there sync to Drive automatically:

```
POCKET_NOTES_DIR=G:/My Drive/MyNotes
# A folder shared with you, by its ID from the Drive URL:
POCKET_NOTES_DIR=G:/.shortcut-targets-by-id/<folder-id>/<folder-name>
```

## Output

```
PocketNotes/
├── NOTEBOOK.md                 # index: newest first, grouped by month (title, date/time, summary)
├── state.json
└── notes/2026/2026-12-15_1730_weekly-sync-q3-planning.md
```

Each note file has YAML front matter (id, title, date, duration, tags, summary), followed by these sections: **Summary**, **Action items** and **Transcript** (`[mm:ss] Speaker: text`).

## Tests

```powershell
pip install pytest
python -m pytest tests
```
