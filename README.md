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

## Automatic export with a webhook

Pocket can call a webhook when a recording is summarized. The receiver in `pocket_export/webhook.py` handles the call: it fetches that recording and writes its note and the notebook index straight away. It runs on this PC, and [ngrok](https://ngrok.com) gives it a public HTTPS address.

```
Pocket --POST--> https://<NGROK_DOMAIN>/pocket-webhook --ngrok--> localhost:8787 --> notes folder (Google Drive)
```

- **Events:** `summary.completed` and the later summary, action-item, transcript and speaker-name events create or refresh the note. `recording.deleted` removes it. All other events are acknowledged and ignored.
- **Security:** each request's `X-HeyPocket-Signature` (HMAC-SHA256 of `timestamp.body`) is checked against `POCKET_WEBHOOK_SECRET`. Requests more than 5 minutes old are rejected. The server listens only on `127.0.0.1`.
- **Missed events:** Pocket never re-sends a failed delivery. To make up for that, the receiver runs an incremental sync of the last 7 days when it starts and then every hour. Recordings made while the PC was off are picked up the next time it starts.

### One-time setup

1. Install ngrok, then connect it to your free account (https://dashboard.ngrok.com):
   ```powershell
   winget install ngrok.ngrok
   ngrok config add-authtoken <your-token>
   ```
   In the ngrok dashboard, open **Domains** and claim your free static domain. Put it in `.env` as `NGROK_DOMAIN=...`.
2. In the Pocket app, open **Integrations → Webhooks** and add `https://<NGROK_DOMAIN>/pocket-webhook`. Pocket shows the signing secret only once, so copy it into `.env` as `POCKET_WEBHOOK_SECRET=...` straight away.
3. Start the receiver now and at every login:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -StartNow
   ```

### Day to day

| Task | Command |
|---|---|
| Start / stop by hand | `scripts\start-webhook.ps1` / `scripts\stop-webhook.ps1` |
| Check the tunnel | open `https://<NGROK_DOMAIN>/health` |
| Logs | `logs\webhook.log`, `logs\ngrok.log` |
| Simulate a webhook | `.venv\Scripts\python scripts\send-test-webhook.py <recording-id>` |
| Remove auto-start | `scripts\uninstall-autostart.ps1` |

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
python -m pytest
```
