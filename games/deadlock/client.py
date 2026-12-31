"""Polite HTTP client for the community Deadlock API and Steam news."""
from __future__ import annotations

import logging
import time

import requests

USER_AGENT = (
    "wardogs-stats-deadlock/0.1 "
    "(+daily snapshot; contact via GitHub repo jpip447/wardogs-stats)"
)

log = logging.getLogger("deadlock.client")


class FetchError(RuntimeError):
    pass


class Client:
    """Spaces requests out and retries 429/5xx with backoff."""

    def __init__(self, min_interval: float = 1.0, max_retries: int = 5, timeout: float = 60.0):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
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

    def get_json(self, url: str, params: dict | None = None, allow_404: bool = False):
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
                remaining = r.headers.get("ratelimit-remaining")
                if remaining is not None:
                    log.debug("rate remaining=%s period=%s url=%s", remaining, r.headers.get("ratelimit-period"), url)
                compressed = r.headers.get("x-ch-read-compressed-bytes")
                if compressed:
                    log.info("clickhouse compressed bytes=%s for %s", compressed, r.url)
                if r.status_code == 200:
                    try:
                        return r.json()
                    except ValueError as e:
                        err = f"invalid JSON: {e}"
                elif r.status_code == 404 and allow_404:
                    return None
                elif r.status_code in (429, 503, 504) or r.status_code >= 500:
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
