"""Crawl orchestration: workers fetch pages, discover links and write Markdown."""

import asyncio
import logging
import os
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from site2md import __version__
from site2md.convert import render, to_markdown
from site2md.links import extract_links
from site2md.urls import Scope, is_non_html, url_to_path

log = logging.getLogger(__name__)
USER_AGENT = f"site2md/{__version__}"


@dataclass
class Config:
    start_url: str
    output: Path
    concurrency: int = 4
    delay: float = 0.5
    timeout: float = 20.0


@dataclass
class Summary:
    saved: int = 0
    skipped: int = 0
    errors: int = 0
    pending: int = 0
    error_urls: list[tuple[str, str]] = field(default_factory=list)


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Crawler:
    def __init__(self, config: Config, client: httpx.AsyncClient) -> None:
        self.config = config
        self.client = client
        self.scope = Scope(config.start_url)
        self.summary = Summary()
        self.queue: deque[str] = deque([self.scope.start_url])
        self.seen: set[str] = {self.scope.start_url}
        self.active = 0

    async def run(self) -> Summary:
        workers = [asyncio.create_task(self._worker()) for _ in range(self.config.concurrency)]
        await asyncio.gather(*workers)
        return self.summary

    async def _worker(self) -> None:
        while True:
            if not self.queue:
                if self.active == 0:
                    return
                await asyncio.sleep(0.01)
                continue
            url = self.queue.popleft()
            self.active += 1
            try:
                await self._process(url)
            finally:
                self.active -= 1
            await asyncio.sleep(self.config.delay)

    async def _process(self, url: str) -> None:
        try:
            response = await self.client.get(url)
        except httpx.HTTPError as exc:
            self._error(url, f"{type(exc).__name__}")
            return
        if response.status_code >= 400:
            self._error(url, f"HTTP {response.status_code}")
            return
        page_html = response.text
        base, hrefs = extract_links(page_html, url)
        for href in hrefs:
            link = self.scope.normalize(href, base)
            if link and self.scope.contains(link) and not is_non_html(link):
                if link not in self.seen:
                    self.seen.add(link)
                    self.queue.append(link)
        doc = to_markdown(page_html, url)
        if doc is None:
            self.summary.skipped += 1
            return
        write_atomic(self.config.output / url_to_path(url), render(doc, url))
        self.summary.saved += 1

    def _error(self, url: str, reason: str) -> None:
        log.warning("error %s: %s", url, reason)
        self.summary.errors += 1
        self.summary.error_urls.append((url, reason))


async def crawl(config: Config, transport: httpx.AsyncBaseTransport | None = None) -> Summary:
    async with httpx.AsyncClient(
        transport=transport,
        follow_redirects=True,
        timeout=config.timeout,
        headers={"user-agent": USER_AGENT},
    ) as client:
        return await Crawler(config, client).run()


def run(config: Config, transport: httpx.AsyncBaseTransport | None = None) -> Summary:
    return asyncio.run(crawl(config, transport))
