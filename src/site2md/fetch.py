"""Polite page fetching: global request spacing, retries, checked redirects, HTML only."""

import asyncio
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

log = logging.getLogger(__name__)
HTML_TYPES = ("text/html", "application/xhtml+xml")
RETRY_STATUSES = {429, 500, 502, 503, 504}
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
MAX_RETRY_AFTER = 60.0
MAX_REDIRECTS = 10

# follow(location, current_url) -> (next_url, stop_reason). A stop reason ends the fetch
# before the next URL is requested.
FollowCheck = Callable[[str, str], tuple[str | None, str | None]]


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
    """Seconds to wait from a Retry-After header (delta-seconds or HTTP date), capped."""
    value = response.headers.get("retry-after")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        seconds = (when - datetime.now(UTC)).total_seconds()
    if not math.isfinite(seconds):
        return None
    return min(max(seconds, 0.0), MAX_RETRY_AFTER)


async def get_with_retries(
    client: httpx.AsyncClient,
    url: str,
    throttle: Throttle,
    attempts: int = 3,
    follow_redirects: bool = False,
) -> tuple[httpx.Response | None, str]:
    """GET with retries for network errors, 429 and 5xx. Returns (response, last_reason)."""
    reason = ""
    wait = 0.0
    for attempt in range(attempts):
        if attempt:
            log.debug("retry %d for %s (%s)", attempt, url, reason)
            await asyncio.sleep(wait)
        await throttle.wait()
        try:
            response = await client.get(url, follow_redirects=follow_redirects)
        except httpx.HTTPError as exc:
            reason = type(exc).__name__
            wait = throttle.delay * 2**attempt
            continue
        if response.status_code in RETRY_STATUSES:
            reason = f"HTTP {response.status_code}"
            retry_after = _retry_after(response)
            wait = retry_after if retry_after is not None else throttle.delay * 2**attempt
            continue
        return response, ""
    return None, reason


async def fetch_page(
    client: httpx.AsyncClient,
    url: str,
    throttle: Throttle,
    follow: FollowCheck,
    attempts: int = 3,
) -> Fetched:
    """Fetch an HTML page, checking every redirect hop before requesting it."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        response, reason = await get_with_retries(client, current, throttle, attempts)
        if response is None:
            return Fetched(False, reason, current)
        location = response.headers.get("location")
        if response.status_code in REDIRECT_STATUSES and location:
            next_url, stop = follow(location, current)
            if stop or next_url is None:
                return Fetched(False, stop or "bad-redirect", next_url or location)
            current = next_url
            continue
        if response.status_code >= 400:
            return Fetched(False, f"HTTP {response.status_code}", current)
        content_type = response.headers.get("content-type", "").lower()
        if not content_type.startswith(HTML_TYPES):
            return Fetched(False, "non-html", current)
        return Fetched(True, final_url=current, text=response.text)
    return Fetched(False, "too-many-redirects", current)
