"""Export logic shared by the CLI and the webhook receiver."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from .client import PocketAPIError, PocketClient
from .notebook import save_state, write_note
from .notes import build_note

log = logging.getLogger("pocket_export")

IN_PROGRESS_STATES = {"recording", "uploading", "processing", "transcribing", "pending", "queued"}


def new_counts() -> dict[str, int]:
    return {"new": 0, "updated": 0, "unchanged": 0, "skipped": 0, "failed": 0}


def export_recording(client: PocketClient, out_dir: Path, state: dict, rec_id: str,
                     summary: dict | None = None, dump_raw: bool = False) -> str:
    """Fetch one recording and write its note. Returns new/updated/skipped/failed."""
    summary = summary or {}
    title = summary.get("title") or rec_id
    prev = state.get(rec_id)

    try:
        detail = client.get_recording(rec_id)
    except PocketAPIError as exc:
        log.warning("Could not fetch %s: %s", title, exc)
        return "failed"

    if dump_raw:
        raw_dir = out_dir / "raw"
        raw_dir.mkdir(exist_ok=True)
        (raw_dir / f"{rec_id}.json").write_text(
            json.dumps(detail, indent=2, ensure_ascii=False), encoding="utf-8")

    record = {**summary, **detail}
    note = build_note(record)
    if not note.transcript and not note.summary_md:
        log.info("Skipping %s (no transcript or summary yet)", note.title)
        return "skipped"

    rel = write_note(note, out_dir, prev.get("file") if prev else None)
    state[rec_id] = {"file": rel, "updated_at": str(record.get("updated_at") or "")}
    save_state(out_dir, state)  # persist progress incrementally
    log.info("%s %s -> %s", "Updated" if prev else "Saved", note.title, rel)
    return "updated" if prev else "new"


def sync(client: PocketClient, out_dir: Path, state: dict, since: str | None = None,
         until: str | None = None, force: bool = False, limit: int | None = None,
         dump_raw: bool = False) -> dict[str, int]:
    """Export every new or changed recording in the date range. Raises PocketAPIError
    if listing fails; per-recording failures are counted instead."""
    counts = new_counts()
    for i, summary in enumerate(client.list_recordings(since, until)):
        if limit is not None and i >= limit:
            break
        rec_id = str(summary.get("id", ""))
        if not rec_id:
            continue
        prev = state.get(rec_id)
        updated_at = str(summary.get("updated_at") or "")

        if prev and not force and prev.get("updated_at") == updated_at \
                and (out_dir / prev.get("file", "")).is_file():
            counts["unchanged"] += 1
            continue
        if str(summary.get("state") or "").lower() in IN_PROGRESS_STATES:
            log.info("Skipping %s (still %s)", summary.get("title") or rec_id, summary.get("state"))
            counts["skipped"] += 1
            continue

        counts[export_recording(client, out_dir, state, rec_id, summary, dump_raw)] += 1
    return counts


def remove_recording(out_dir: Path, state: dict, rec_id: str) -> bool:
    """Delete a recording's note file and state entry. True if something was removed."""
    prev = state.pop(rec_id, None)
    if not prev:
        return False
    path = out_dir / prev.get("file", "")
    if prev.get("file") and path.is_file():
        path.unlink()
    save_state(out_dir, state)
    log.info("Removed deleted recording %s (%s)", rec_id, prev.get("file"))
    return True
