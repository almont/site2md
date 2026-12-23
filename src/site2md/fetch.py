"""Polite page fetching: global request spacing, retries and HTML-only filtering."""

import asyncio
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

log = logging.getLogger(__name__)
HTML_TYPES = ("text/html", "application/xhtml+xml")
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER = 60.0


@dataclass
class Fetched:
    ok: bool
    reason: str = ""
    final_url: str = ""
    text: str = ""


class Throttle:
    """Keeps at least `delay` seconds between the starts of any two requests."""

    def __init__(self, delay: float) -> None:
        self.delay = delay
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def wait(self) -> None:
        async with self._lock:
            pause = self._last + self.delay - time.monotonic()
            if pause > 0:
                await asyncio.sleep(pause)
            self._last = time.monotonic()


def _retry_after(response: httpx.Response) -> float | None:
    try:
        seconds = float(response.headers["retry-after"])
    except (KeyError, ValueError):
        return None  # missing, or an HTTP date: fall back to exponential backoff
    return min(max(seconds, 0.0), MAX_RETRY_AFTER) if math.isfinite(seconds) else None


async def fetch_page(
    client: httpx.AsyncClient,
    url: str,
    throttle: Throttle,
    in_scope: Callable[[str], bool],
    attempts: int = 3,
) -> Fetched:
    reason = ""
    wait = 0.0
    for attempt in range(attempts):
        if attempt:
            log.debug("retry %d for %s (%s)", attempt, url, reason)
            await asyncio.sleep(wait)
        await throttle.wait()
        try:
            response = await client.get(url)
        except httpx.HTTPError as exc:
            reason = type(exc).__name__
            wait = throttle.delay * 2**attempt
            continue
        final_url = str(response.url)
        if not in_scope(final_url):
            return Fetched(False, "redirect-external", final_url)
        if response.status_code in RETRY_STATUSES:
            reason = f"HTTP {response.status_code}"
            retry_after = _retry_after(response)
            wait = retry_after if retry_after is not None else throttle.delay * 2**attempt
            continue
        if response.status_code >= 400:
            return Fetched(False, f"HTTP {response.status_code}", final_url)
        content_type = response.headers.get("content-type", "").lower()
        if not content_type.startswith(HTML_TYPES):
            return Fetched(False, "non-html", final_url)
        return Fetched(True, final_url=final_url, text=response.text)
    return Fetched(False, reason)
