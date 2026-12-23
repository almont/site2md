"""robots.txt rules, fetched with httpx and parsed with protego."""

import logging

import httpx
from protego import Protego

log = logging.getLogger(__name__)


class Robots:
    def __init__(self, parser: Protego | None, user_agent: str) -> None:
        self.parser = parser
        self.user_agent = user_agent

    def allowed(self, url: str) -> bool:
        return self.parser is None or self.parser.can_fetch(url, self.user_agent)

    @property
    def crawl_delay(self) -> float:
        if self.parser is None:
            return 0.0
        return float(self.parser.crawl_delay(self.user_agent) or 0.0)


async def load_robots(client: httpx.AsyncClient, origin: str, user_agent: str) -> Robots:
    """RFC 9309: a missing robots.txt (4xx) allows everything; an unreachable one blocks all."""
    try:
        response = await client.get(f"{origin}/robots.txt")
        status: object = response.status_code
    except httpx.HTTPError as exc:
        response, status = None, type(exc).__name__
    if response is None or response.status_code == 429 or response.status_code >= 500:
        log.warning("robots.txt unreachable (%s); treating the site as disallowed", status)
        return Robots(Protego.parse("User-agent: *\nDisallow: /"), user_agent)
    if response.status_code != 200:
        return Robots(None, user_agent)
    return Robots(Protego.parse(response.text), user_agent)
