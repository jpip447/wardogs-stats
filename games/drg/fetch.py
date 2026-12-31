"""Polite HTTP helper for the free DRG and Steam endpoints."""
from __future__ import annotations

import logging
import time

import requests

USER_AGENT = (
    "wardogs-stats-drg/0.1 "
    "(+daily snapshot and weekly Deep Dive briefing; contact via GitHub repo)"
)

log = logging.getLogger("drg.fetch")


class FetchError(RuntimeError):
    pass


class Client:
    """Spaces requests out and retries network errors, 429, and 5xx."""

    def __init__(self, min_interval: float = 1.0, max_retries: int = 5, timeout: float = 30.0):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json,text/html,*/*"})
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.timeout = timeout
        self._last = 0.0
        self.request_count = 0

    def _throttle(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def get(self, url: str, params: dict | None = None, allow_404: bool = False) -> requests.Response | None:
        attempt = 0
        while True:
            attempt += 1
            self._throttle()
            self.request_count += 1
            retry_after = None
            try:
                r = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as e:
                err = f"network error: {e}"
            else:
                if r.status_code == 200:
                    return r
                if r.status_code == 404 and allow_404:
                    return None
                if r.status_code == 429 or r.status_code >= 500:
                    err = f"HTTP {r.status_code}"
                    ra = r.headers.get("Retry-After")
                    if ra:
                        try:
                            retry_after = float(ra)
                        except ValueError:
                            retry_after = None
                else:
                    raise FetchError(f"GET {r.url} -> HTTP {r.status_code}: {r.text[:200]}")
            if attempt > self.max_retries:
                raise FetchError(f"GET {url} failed after {attempt} attempts: {err}")
            delay = retry_after if retry_after is not None else min(60.0, 2.0 ** attempt)
            log.warning("%s for %s (attempt %d/%d); retrying in %.1fs",
                        err, url, attempt, self.max_retries + 1, delay)
            time.sleep(delay)

    def get_json(self, url: str, params: dict | None = None, allow_404: bool = False):
        r = self.get(url, params=params, allow_404=allow_404)
        if r is None:
            return None
        try:
            return r.json()
        except ValueError as e:
            raise FetchError(f"invalid JSON from {url}: {e}") from e

    def get_text(self, url: str, params: dict | None = None) -> str:
        r = self.get(url, params=params)
        assert r is not None
        return r.text
