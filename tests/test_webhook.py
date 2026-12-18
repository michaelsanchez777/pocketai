import hashlib
import hmac
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from pocket_export.notebook import load_state
from pocket_export.webhook import (Processor, make_handler, parse_event, verify_signature,
                                   WEBHOOK_PATH)

from test_export import RECORDING

SECRET = "whsec_test"


def sign(body: bytes, ts: int | None = None, secret: str = SECRET) -> tuple[str, str]:
    ts = str(int(time.time() * 1000) if ts is None else ts)
    sig = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return ts, sig


class FakeClient:
    def __init__(self):
        self.fetched = []

    def get_recording(self, rec_id):
        self.fetched.append(rec_id)
        return dict(RECORDING, id=rec_id)

    def list_recordings(self, start_date=None, end_date=None):
        return iter([])


BODY = json.dumps({"event": "summary.completed",
                   "recording": {"id": "rec_123", "title": "Weekly sync"}}).encode()


# ------------------------------------------------------------------ signature
def test_signature_valid():
    ts, sig = sign(BODY)
    assert verify_signature(SECRET, ts, BODY, sig)
    assert verify_signature(SECRET, ts, BODY, "sha256=" + sig.upper())


@pytest.mark.parametrize("case", ["tampered", "wrong_secret", "stale", "missing", "garbage_ts"])
def test_signature_rejected(case):
    ts, sig = sign(BODY)
    if case == "tampered":
        assert not verify_signature(SECRET, ts, BODY + b" ", sig)
    elif case == "wrong_secret":
        assert not verify_signature("other", ts, BODY, sig)
    elif case == "stale":
        old_ts, old_sig = sign(BODY, ts=int(time.time() * 1000) - 10 * 60 * 1000)
        assert not verify_signature(SECRET, old_ts, BODY, old_sig)
    elif case == "missing":
        assert not verify_signature(SECRET, None, BODY, sig)
        assert not verify_signature(SECRET, ts, BODY, None)
    else:
        assert not verify_signature(SECRET, "abc", BODY, sig)


def test_parse_event():
    assert parse_event(BODY) == ("summary.completed", "rec_123")
    with pytest.raises(ValueError):
        parse_event(b"not json")


# ------------------------------------------------------------------ processor
def test_submit_routing_and_debounce(tmp_path):
    proc = Processor(FakeClient(), tmp_path, debounce_s=10)
    assert proc.submit("recording.created", "r1") == "ignored"
    assert proc.submit("transcription.completed", "r1") == "ignored"
    assert proc.submit("summary.completed", "") == "ignored"
    assert proc.submit("summary.completed", "r1") == "export"
    assert proc.submit("speakers.labeled", "r1") == "export"   # collapsed with the first
    assert proc.take_ready(now=time.monotonic()) == []          # still within debounce
    assert proc.take_ready(now=time.monotonic() + 11) == [("r1", "export")]
    assert proc.take_ready(now=time.monotonic() + 11) == []


def test_delete_wins_over_refresh(tmp_path):
    proc = Processor(FakeClient(), tmp_path)
    proc.submit("recording.deleted", "r1")
    proc.submit("summary.updated", "r1")
    assert proc.take_ready(now=time.monotonic() + 60) == [("r1", "delete")]


def test_export_then_delete(tmp_path):
    client = FakeClient()
    proc = Processor(client, tmp_path)
    proc.handle([("rec_123", "export")])
    state = load_state(tmp_path)
    note_file = tmp_path / state["rec_123"]["file"]
    assert note_file.is_file() and client.fetched == ["rec_123"]
    assert "Weekly sync" in (tmp_path / "NOTEBOOK.md").read_text(encoding="utf-8")

    proc.handle([("rec_123", "delete")])
    assert not note_file.exists() and "rec_123" not in load_state(tmp_path)
    assert "Weekly sync" not in (tmp_path / "NOTEBOOK.md").read_text(encoding="utf-8")


# --------------------------------------------------------------------- server
@pytest.fixture
def server(tmp_path):
    proc = Processor(FakeClient(), tmp_path, debounce_s=0.1)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(proc, SECRET))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield proc, f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def post(url, body, headers):
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def test_server_accepts_signed_and_rejects_unsigned(server, tmp_path):
    proc, base = server
    ts, sig = sign(BODY)
    status, data = post(base + WEBHOOK_PATH, BODY,
                        {"X-HeyPocket-Timestamp": ts, "X-HeyPocket-Signature": sig})
    assert status == 200 and data["action"] == "export"

    status, _ = post(base + WEBHOOK_PATH, BODY, {})
    assert status == 401
    status, _ = post(base + "/other", BODY, {})
    assert status == 404
    with urllib.request.urlopen(base + "/health", timeout=5) as resp:
        assert resp.status == 200

    # the worker exports it after the debounce
    proc._next_catchup = float("inf")
    worker = proc.start()
    deadline = time.time() + 5
    while time.time() < deadline and "rec_123" not in load_state(tmp_path):
        time.sleep(0.05)
    proc.stop()
    worker.join(timeout=2)
    assert "rec_123" in load_state(tmp_path)
