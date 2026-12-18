"""CLI: python -m pocket_export [--out DIR] [--since YYYY-MM-DD] [--until YYYY-MM-DD] ..."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from .client import PocketAPIError, PocketClient
from .notebook import load_state, save_state, write_index, write_note
from .notes import build_note

log = logging.getLogger("pocket_export")

IN_PROGRESS_STATES = {"recording", "uploading", "processing", "transcribing", "pending", "queued"}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="pocket_export",
        description="Download PocketAI notes and organize them into a Markdown notebook.")
    p.add_argument("--out", type=Path,
                   help="output directory (default: $POCKET_NOTES_DIR, else ./PocketNotes). "
                        "A Google Drive for Desktop folder works and syncs automatically.")
    p.add_argument("--since", help="only recordings on/after this date (YYYY-MM-DD)")
    p.add_argument("--until", help="only recordings on/before this date (YYYY-MM-DD)")
    p.add_argument("--limit", type=int, help="process at most N recordings")
    p.add_argument("--force", action="store_true", help="re-download every note")
    p.add_argument("--dump-raw", action="store_true",
                   help="also save the raw API JSON of each recording under raw/")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def load_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


def resolve_out_dir(cli_value: Path | None) -> Path:
    if cli_value:
        return cli_value
    env_value = os.environ.get("POCKET_NOTES_DIR", "").strip().strip('"')
    return Path(os.path.expandvars(os.path.expanduser(env_value))) if env_value else Path("PocketNotes")


def main(argv: list[str] | None = None) -> int:
    load_env()
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    for stream in (sys.stdout, sys.stderr):  # Windows consoles + unicode titles
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    api_key = os.environ.get("POCKET_API_KEY", "").strip()
    if not api_key:
        log.error("Set POCKET_API_KEY in your environment or in a .env file.")
        return 2

    out_dir = resolve_out_dir(args.out)
    if out_dir.anchor and not Path(out_dir.anchor).exists():
        log.error("Output drive %s is not available (is Google Drive for Desktop running?)",
                  out_dir.anchor)
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    log.info("Saving notes to %s", out_dir.resolve())
    state = load_state(out_dir)
    client = PocketClient(api_key)
    counts = {"new": 0, "updated": 0, "unchanged": 0, "skipped": 0, "failed": 0}

    try:
        for i, summary in enumerate(client.list_recordings(args.since, args.until)):
            if args.limit is not None and i >= args.limit:
                break
            rec_id = str(summary.get("id", ""))
            if not rec_id:
                continue
            title = summary.get("title") or rec_id
            prev = state.get(rec_id)
            updated_at = str(summary.get("updated_at") or "")

            if prev and not args.force and prev.get("updated_at") == updated_at \
                    and (out_dir / prev.get("file", "")).is_file():
                counts["unchanged"] += 1
                continue
            if str(summary.get("state") or "").lower() in IN_PROGRESS_STATES:
                log.info("Skipping %s (still %s)", title, summary.get("state"))
                counts["skipped"] += 1
                continue

            try:
                detail = client.get_recording(rec_id)
            except PocketAPIError as exc:
                log.warning("Could not fetch %s: %s", title, exc)
                counts["failed"] += 1
                continue

            if args.dump_raw:
                raw_dir = out_dir / "raw"
                raw_dir.mkdir(exist_ok=True)
                (raw_dir / f"{rec_id}.json").write_text(
                    json.dumps(detail, indent=2, ensure_ascii=False), encoding="utf-8")

            note = build_note({**summary, **detail})
            if not note.transcript and not note.summary_md:
                log.info("Skipping %s (no transcript or summary yet)", title)
                counts["skipped"] += 1
                continue

            rel = write_note(note, out_dir, prev.get("file") if prev else None)
            state[rec_id] = {"file": rel, "updated_at": updated_at}
            save_state(out_dir, state)  # persist progress incrementally
            counts["updated" if prev else "new"] += 1
            log.info("%s %s -> %s", "Updated" if prev else "Saved", note.title, rel)
    except PocketAPIError as exc:
        log.error("%s", exc)
        save_state(out_dir, state)
        write_index(out_dir)
        return 1

    save_state(out_dir, state)
    total = write_index(out_dir)
    log.info("Done: %s. Notebook has %d notes -> %s",
             ", ".join(f"{v} {k}" for k, v in counts.items()), total,
             (out_dir / "NOTEBOOK.md").resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
