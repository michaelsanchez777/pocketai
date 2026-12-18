"""Settings shared by the CLI and the webhook receiver."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

log = logging.getLogger("pocket_export")


def load_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


def fix_console_encoding() -> None:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles + unicode titles
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


def api_key() -> str:
    return os.environ.get("POCKET_API_KEY", "").strip()


def resolve_out_dir(cli_value: Path | None = None) -> Path:
    if cli_value:
        return cli_value
    env_value = os.environ.get("POCKET_NOTES_DIR", "").strip().strip('"')
    return Path(os.path.expandvars(os.path.expanduser(env_value))) if env_value else Path("PocketNotes")


def prepare_out_dir(out_dir: Path) -> bool:
    """Create the output folder; False if its drive (e.g. Google Drive G:) is not mounted."""
    if out_dir.anchor and not Path(out_dir.anchor).exists():
        log.error("Output drive %s is not available (is Google Drive for Desktop running?)",
                  out_dir.anchor)
        return False
    out_dir.mkdir(parents=True, exist_ok=True)
    return True
