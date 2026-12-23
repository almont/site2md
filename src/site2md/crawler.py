"""Crawl orchestration: workers fetch pages, discover links and write Markdown."""

import asyncio
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from site2md import __version__
from site2md.convert import render, to_markdown
from site2md.links import extract_links
from site2md.state import DONE, ERROR, PENDING, SKIPPED, State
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
    restart: bool = False

    @property
    def state_path(self) -> Path:
        return self.output / ".crawl-state.db"


@dataclass
class Summary:
    saved: int = 0
    skipped: int = 0
    errors: int = 0
    pending: int = 0
    problems: list[tuple[str, str, str]] = field(default_factory=list)


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Crawler:
    def __init__(self, config: Config, client: httpx.AsyncClient, state: State) -> None:
        self.config = config
        self.client = client
        self.state = state
        self.scope = Scope(config.start_url)
        self.state.add(self.scope.start_url, 0)
        self.active = 0

    async def run(self) -> Summary:
        workers = [asyncio.create_task(self._worker()) for _ in range(self.config.concurrency)]
        await asyncio.gather(*workers)
        return self.summary()

    def summary(self) -> Summary:
        counts = self.state.counts()
        return Summary(
            saved=counts[DONE],
            skipped=counts[SKIPPED],
            errors=counts[ERROR],
            pending=counts[PENDING],
            problems=self.state.problems(),
        )

    async def _worker(self) -> None:
        while True:
            claimed = self.state.claim()
            if claimed is None:
                if self.active == 0:
                    return
                await asyncio.sleep(0.01)
                continue
            url, depth = claimed
            self.active += 1
            try:
                await self._process(url, depth)
            finally:
                self.active -= 1
            await asyncio.sleep(self.config.delay)

    async def _process(self, url: str, depth: int) -> None:
        try:
            response = await self.client.get(url)
        except httpx.HTTPError as exc:
            self._finish(url, ERROR, type(exc).__name__)
            return
        if response.status_code >= 400:
            self._finish(url, ERROR, f"HTTP {response.status_code}")
            return
        page_html = response.text
        base, hrefs = extract_links(page_html, url)
        for href in hrefs:
            link = self.scope.normalize(href, base)
            if link and self.scope.contains(link) and not is_non_html(link):
                self.state.add(link, depth + 1)
        doc = to_markdown(page_html, url)
        if doc is None:
            self._finish(url, SKIPPED, "empty-content")
            return
        path = self.state.path_for(url) or url_to_path(url)
        write_atomic(self.config.output / path, render(doc, url))
        self._finish(url, DONE)

    def _finish(self, url: str, status: str, reason: str | None = None) -> None:
        if status == ERROR:
            log.warning("error %s: %s", url, reason)
        self.state.finish(url, status, reason)


async def crawl(config: Config, transport: httpx.AsyncBaseTransport | None = None) -> Summary:
    async with httpx.AsyncClient(
        transport=transport,
        follow_redirects=True,
        timeout=config.timeout,
        headers={"user-agent": USER_AGENT},
    ) as client:
        state = State(config.state_path, Scope(config.start_url).start_url, config.restart)
        try:
            return await Crawler(config, client, state).run()
        finally:
            state.close()


def run(config: Config, transport: httpx.AsyncBaseTransport | None = None) -> Summary:
    return asyncio.run(crawl(config, transport))
