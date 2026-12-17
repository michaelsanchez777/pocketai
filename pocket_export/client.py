"""Minimal client for the Pocket public API (https://docs.heypocketai.com/docs/api)."""

from __future__ import annotations

import logging
import time
from typing import Any, Iterator

import requests

log = logging.getLogger(__name__)

BASE_URL = "https://public.heypocketai.com/api/v1"
PAGE_LIMIT = 100  # documented maximum


class PocketAPIError(RuntimeError):
    pass


class PocketClient:
    def __init__(self, api_key: str, base_url: str = BASE_URL,
                 max_retries: int = 5, timeout: float = 30.0) -> None:
        if not api_key:
            raise ValueError("A Pocket API key is required (POCKET_API_KEY).")
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "pocket-export/0.1",
        })

    # ------------------------------------------------------------------ http
    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict:
        url = f"{self.base_url}{path}"
        delay = 1.0
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                if attempt == self.max_retries:
                    raise PocketAPIError(f"GET {path} failed: {exc}") from exc
                log.warning("Network error on %s (%s); retrying in %.0fs", path, exc, delay)
                time.sleep(delay)
                delay *= 2
                continue

            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == self.max_retries:
                    break
                wait = _retry_after(resp) or delay
                log.warning("HTTP %s on %s; retrying in %.0fs", resp.status_code, path, wait)
                time.sleep(wait)
                delay *= 2
                continue

            if resp.status_code == 401:
                raise PocketAPIError("Unauthorized (401): check your POCKET_API_KEY.")
            if resp.status_code == 404:
                raise PocketAPIError(f"Not found (404): {path}")
            if not resp.ok:
                raise PocketAPIError(f"HTTP {resp.status_code} on {path}: {resp.text[:300]}")

            body = resp.json()
            if isinstance(body, dict) and body.get("success") is False:
                raise PocketAPIError(
                    f"API error on {path}: {body.get('error_code')} {body.get('error')}")
            return body

        raise PocketAPIError(f"GET {path} failed after {self.max_retries} retries "
                             f"(last status {resp.status_code}).")

    # ------------------------------------------------------------- endpoints
    def list_recordings(self, start_date: str | None = None,
                        end_date: str | None = None) -> Iterator[dict]:
        """Yield every recording (summary objects), walking all pages."""
        page = 1
        while True:
            params: dict[str, Any] = {"page": page, "limit": PAGE_LIMIT}
            if start_date:
                params["start_date"] = start_date
            if end_date:
                params["end_date"] = end_date
            body = self._get("/public/recordings", params)
            items = body.get("data") or []
            yield from items
            pagination = body.get("pagination") or {}
            if not pagination.get("has_more") or not items:
                return
            page += 1

    def get_recording(self, recording_id: str) -> dict:
        """Return full recording details, including transcript and summarizations."""
        body = self._get(
            f"/public/recordings/{recording_id}",
            {"include_transcript": "true", "include_summarizations": "true"},
        )
        return body.get("data") or {}


def _retry_after(resp: requests.Response) -> float | None:
    value = resp.headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None
