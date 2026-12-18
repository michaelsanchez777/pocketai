"""CLI: python -m pocket_export [--out DIR] [--since YYYY-MM-DD] [--until YYYY-MM-DD] ..."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .client import PocketAPIError, PocketClient
from .config import api_key, fix_console_encoding, load_env, prepare_out_dir, resolve_out_dir
from .notebook import load_state, save_state, write_index
from .sync import sync

log = logging.getLogger("pocket_export")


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


def main(argv: list[str] | None = None) -> int:
    load_env()
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    fix_console_encoding()

    key = api_key()
    if not key:
        log.error("Set POCKET_API_KEY in your environment or in a .env file.")
        return 2

    out_dir = resolve_out_dir(args.out)
    if not prepare_out_dir(out_dir):
        return 2
    log.info("Saving notes to %s", out_dir.resolve())
    state = load_state(out_dir)

    try:
        counts = sync(PocketClient(key), out_dir, state, args.since, args.until,
                      args.force, args.limit, args.dump_raw)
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
