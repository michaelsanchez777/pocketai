"""Send a signed test webhook to the receiver, as Pocket would.

Usage: python scripts/send-test-webhook.py RECORDING_ID [--url URL] [--event summary.completed]

RECORDING_ID must be one of your real recordings: the receiver fetches it from the API.
The signing secret is read from POCKET_WEBHOOK_SECRET in .env.
"""

import argparse
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def main() -> None:
    port = os.environ.get("POCKET_WEBHOOK_PORT", "8787")
    p = argparse.ArgumentParser()
    p.add_argument("recording_id")
    p.add_argument("--url", default=f"http://127.0.0.1:{port}/pocket-webhook")
    p.add_argument("--event", default="summary.completed")
    args = p.parse_args()

    secret = os.environ.get("POCKET_WEBHOOK_SECRET", "")
    body = json.dumps({"event": args.event, "recording": {"id": args.recording_id}}).encode()
    ts = str(int(time.time() * 1000))
    headers = {"Content-Type": "application/json", "User-Agent": "send-test-webhook"}
    if secret:
        headers["X-HeyPocket-Timestamp"] = ts
        headers["X-HeyPocket-Signature"] = hmac.new(
            secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    else:
        print("POCKET_WEBHOOK_SECRET is not set: sending unsigned.")

    req = urllib.request.Request(args.url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            print(resp.status, resp.read().decode())
    except urllib.error.HTTPError as err:
        print(err.code, err.read().decode())


if __name__ == "__main__":
    main()
