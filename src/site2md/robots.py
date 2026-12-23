"""robots.txt rules, fetched with httpx and parsed with protego."""

import logging

import httpx
from protego import Protego

from site2md.fetch import Throttle, get_with_retries

log = logging.getLogger(__name__)


class Robots:
    def __init__(
        self, parser: Protego | None, user_agent: str, blocked_reason: str | None = None
    ) -> None:
        self.parser = parser
        self.user_agent = user_agent
        self.blocked_reason = blocked_reason

    def allowed(self, url: str) -> bool:
        if self.blocked_reason:
            return False
        return self.parser is None or self.parser.can_fetch(url, self.user_agent)

    @property
    def crawl_delay(self) -> float:
        if self.parser is None:
            return 0.0
        return float(self.parser.crawl_delay(self.user_agent) or 0.0)


async def load_robots(
    client: httpx.AsyncClient, origin: str, user_agent: str, throttle: Throttle
) -> Robots:
    """RFC 9309: a missing robots.txt (4xx) allows everything.

    One that stays unreachable after retries (network error, 429, 5xx) blocks the whole site.
    """
    response, reason = await get_with_retries(
        client, f"{origin}/robots.txt", throttle, follow_redirects=True
    )
    if response is None:
        log.warning("robots.txt unreachable (%s); treating the site as disallowed", reason)
        return Robots(None, user_agent, blocked_reason=reason)
    if response.status_code != 200:
        return Robots(None, user_agent)
    return Robots(Protego.parse(response.text), user_agent)
