"""Webhook receiver: Pocket calls it when a recording changes, and the note is exported.

Run:  python -m pocket_export.webhook [--port 8787]

Pocket delivers each event once with no retries (https://docs.heypocketai.com/docs/api/webhooks),
so the receiver also runs an incremental catch-up sync at startup and periodically.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import logging.handlers
import os
import sys
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .client import PocketClient
from .config import api_key, fix_console_encoding, load_env, prepare_out_dir, resolve_out_dir
from .notebook import load_state, write_index
from .sync import export_recording, remove_recording, sync

log = logging.getLogger("pocket_export")

WEBHOOK_PATH = "/pocket-webhook"
MAX_BODY = 5 * 1024 * 1024
SIGNATURE_TOLERANCE_S = 300
LOG_DIR = Path(__file__).resolve().parents[1] / "logs"

EXPORT_EVENTS = {
    "summary.completed", "summary.regenerated", "summary.updated",
    "action_items.regenerated", "action_items.updated",
    "transcript.edited", "speakers.labeled",
}
DELETE_EVENTS = {"recording.deleted"}


# --------------------------------------------------------------- signature
def verify_signature(secret: str, timestamp: str | None, body: bytes, signature: str | None,
                     now_ms: float | None = None,
                     tolerance_s: float = SIGNATURE_TOLERANCE_S) -> bool:
    """HMAC-SHA256 (hex) of "{timestamp}.{rawBody}", timestamp in Unix ms."""
    if not (secret and timestamp and signature):
        return False
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    if abs(now_ms - ts) > tolerance_s * 1000:
        return False
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + body,
                        hashlib.sha256).hexdigest()
    sig = signature.strip().lower()
    if sig.startswith("sha256="):
        sig = sig[len("sha256="):]
    return hmac.compare_digest(expected, sig)


def parse_event(body: bytes) -> tuple[str, str]:
    """Return (event, recording_id) from a webhook payload. Raises ValueError on bad JSON."""
    payload = json.loads(body.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("payload is not an object")
    rec = payload.get("recording") if isinstance(payload.get("recording"), dict) else {}
    rec_id = rec.get("id") or payload.get("recordingId") or payload.get("recording_id") or ""
    return str(payload.get("event") or ""), str(rec_id)


# --------------------------------------------------------------- processor
class Processor:
    """Collapses bursts of events per recording and exports them on one worker thread,
    so state.json and NOTEBOOK.md are only ever written by a single thread."""

    def __init__(self, client: PocketClient, out_dir: Path, debounce_s: float = 10.0,
                 catchup_minutes: float = 60.0, catchup_days: int = 7) -> None:
        self.client = client
        self.out_dir = out_dir
        self.debounce_s = debounce_s
        self.catchup_s = catchup_minutes * 60
        self.catchup_days = catchup_days
        self._cond = threading.Condition()
        self._pending: dict[str, tuple[str, float]] = {}  # rec_id -> (action, ready_at)
        self._next_catchup = 0.0  # run at startup
        self._stop = False

    # called from HTTP threads
    def submit(self, event: str, rec_id: str) -> str:
        if event in DELETE_EVENTS:
            action = "delete"
        elif event in EXPORT_EVENTS:
            action = "export"
        else:
            return "ignored"
        if not rec_id:
            return "ignored"
        with self._cond:
            prev = self._pending.get(rec_id)
            if prev and prev[0] == "delete":
                action = "delete"  # a deletion wins over later refreshes
            self._pending[rec_id] = (action, time.monotonic() + self.debounce_s)
            self._cond.notify()
        return action

    def take_ready(self, now: float | None = None) -> list[tuple[str, str]]:
        now = time.monotonic() if now is None else now
        with self._cond:
            ready = [(rid, a) for rid, (a, at) in self._pending.items() if at <= now]
            for rid, _ in ready:
                del self._pending[rid]
        return ready

    def handle(self, items: list[tuple[str, str]]) -> None:
        if not items:
            return
        if not prepare_out_dir(self.out_dir):
            with self._cond:  # drive not mounted yet: try again in a minute
                for rid, action in items:
                    self._pending.setdefault(rid, (action, time.monotonic() + 60))
            return
        state = load_state(self.out_dir)
        for rid, action in items:
            try:
                if action == "delete":
                    remove_recording(self.out_dir, state, rid)
                else:
                    result = export_recording(self.client, self.out_dir, state, rid)
                    log.info("Webhook export of %s: %s", rid, result)
            except Exception:  # keep the worker alive whatever happens
                log.exception("Failed to process %s (%s)", rid, action)
        write_index(self.out_dir)

    def catch_up(self) -> None:
        if not prepare_out_dir(self.out_dir):
            return
        since = (date.today() - timedelta(days=self.catchup_days)).isoformat()
        state = load_state(self.out_dir)
        try:
            counts = sync(self.client, self.out_dir, state, since=since)
        except Exception:
            log.exception("Catch-up sync failed")
            return
        finally:
            write_index(self.out_dir)
        if counts["new"] or counts["updated"] or counts["failed"]:
            log.info("Catch-up since %s: %s", since,
                     ", ".join(f"{v} {k}" for k, v in counts.items()))

    def run(self) -> None:
        while True:
            with self._cond:
                if self._stop:
                    return
                now = time.monotonic()
                wake = [self._next_catchup] + [at for _, at in self._pending.values()]
                timeout = min(max(0.0, min(wake) - now), 3600.0)
                if timeout > 0:
                    self._cond.wait(timeout)
                    continue
            if time.monotonic() >= self._next_catchup:
                self.catch_up()
                self._next_catchup = time.monotonic() + self.catchup_s
            self.handle(self.take_ready())

    def start(self) -> threading.Thread:
        thread = threading.Thread(target=self.run, name="pocket-worker", daemon=True)
        thread.start()
        return thread

    def stop(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify()


# -------------------------------------------------------------------- http
def make_handler(processor: Processor, secret: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "PocketExport/1.0"

        def _reply(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.split("?")[0] == "/health":
                self._reply(200, {"ok": True})
            else:
                self._reply(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path.split("?")[0] != WEBHOOK_PATH:
                self._reply(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                self._reply(413, {"error": "bad length"})
                return
            body = self.rfile.read(length)

            if secret and not verify_signature(secret,
                                               self.headers.get("X-HeyPocket-Timestamp"),
                                               body,
                                               self.headers.get("X-HeyPocket-Signature")):
                log.warning("Rejected webhook with a bad or missing signature from %s",
                            self.client_address[0])
                self._reply(401, {"error": "invalid signature"})
                return
            try:
                event, rec_id = parse_event(body)
            except (ValueError, UnicodeDecodeError):
                self._reply(400, {"error": "invalid JSON"})
                return
            action = processor.submit(event, rec_id)
            log.info("Webhook %s for %s -> %s", event or "?", rec_id or "?", action)
            self._reply(200, {"ok": True, "action": action})

        def log_message(self, fmt: str, *args) -> None:
            log.debug("%s - %s", self.client_address[0], fmt % args)

    return Handler


# -------------------------------------------------------------------- main
def setup_logging(verbose: bool) -> None:
    LOG_DIR.mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.handlers.RotatingFileHandler(
        LOG_DIR / "webhook.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(fmt)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root = logging.getLogger()
    root.handlers[:] = [file_handler, console]
    root.setLevel(logging.DEBUG if verbose else logging.INFO)


def main(argv: list[str] | None = None) -> int:
    load_env()
    p = argparse.ArgumentParser(prog="pocket_export.webhook",
                                description="Receive Pocket webhooks and export notes.")
    p.add_argument("--host", default="127.0.0.1",
                   help="bind address (default 127.0.0.1; ngrok forwards to it)")
    p.add_argument("--port", type=int, default=int(os.environ.get("POCKET_WEBHOOK_PORT", 8787)))
    p.add_argument("--out", type=Path, help="output directory (default: $POCKET_NOTES_DIR)")
    p.add_argument("--debounce", type=float, default=10.0,
                   help="seconds to wait for more events about the same recording")
    p.add_argument("--catchup-minutes", type=float, default=60.0,
                   help="how often to run a catch-up sync for missed deliveries")
    p.add_argument("--catchup-days", type=int, default=7, help="days the catch-up looks back")
    p.add_argument("--allow-unsigned", action="store_true",
                   help="accept requests without a signature (only for testing)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)

    setup_logging(args.verbose)
    fix_console_encoding()

    key = api_key()
    if not key:
        log.error("Set POCKET_API_KEY in your environment or in a .env file.")
        return 2
    secret = os.environ.get("POCKET_WEBHOOK_SECRET", "").strip()
    if not secret and not args.allow_unsigned:
        log.error("Set POCKET_WEBHOOK_SECRET (the signing secret Pocket showed when you "
                  "created the webhook), or pass --allow-unsigned for local testing.")
        return 2

    out_dir = resolve_out_dir(args.out)
    processor = Processor(PocketClient(key), out_dir, args.debounce,
                          args.catchup_minutes, args.catchup_days)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(processor, secret))
    processor.start()
    log.info("Listening on http://%s:%d%s  (notes -> %s)",
             args.host, args.port, WEBHOOK_PATH, out_dir)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Stopping")
    finally:
        processor.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
