"""Crawl orchestration: workers fetch pages, discover links and write Markdown."""

import asyncio
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from site2md import __version__
from site2md.convert import render, to_markdown
from site2md.fetch import Throttle, fetch_page
from site2md.links import extract_links
from site2md.rewrite import rewrite_links
from site2md.robots import Robots, load_robots
from site2md.state import DONE, ERROR, PENDING, SKIPPED, State
from site2md.urls import Scope, is_non_html

log = logging.getLogger(__name__)
USER_AGENT = f"site2md/{__version__}"
REPORT_NAME = "_report.md"


@dataclass
class Summary:
    saved: int = 0
    skipped: int = 0
    errors: int = 0
    pending: int = 0
    problems: list[tuple[str, str, str]] = field(default_factory=list)


@dataclass
class Config:
    start_url: str
    output: Path
    concurrency: int = 4
    delay: float = 0.5
    timeout: float = 20.0
    max_pages: int | None = None
    max_depth: int | None = None
    restart: bool = False
    on_progress: Callable[[Summary, str], None] | None = None

    @property
    def state_path(self) -> Path:
        return self.output / ".crawl-state.db"


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Crawler:
    def __init__(
        self,
        config: Config,
        client: httpx.AsyncClient,
        state: State,
        robots: Robots,
        scope: Scope,
    ) -> None:
        self.config = config
        self.client = client
        self.state = state
        self.robots = robots
        self.scope = scope
        self.throttle = Throttle(max(config.delay, robots.crawl_delay))
        self.active = 0
        self._discover(scope.start_url, 0)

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

    def _budget_left(self) -> bool:
        if self.config.max_pages is None:
            return True
        counts = self.state.counts()
        return counts[DONE] + self.active < self.config.max_pages

    async def _worker(self) -> None:
        while True:
            claimed = self.state.claim() if self._budget_left() else None
            if claimed is None:
                if self.active == 0:
                    return
                await asyncio.sleep(0.01)
                continue
            url, depth = claimed
            self.active += 1
            try:
                await self._process(url, depth)
            except Exception as exc:  # one bad page must not stop the crawl
                log.debug("unexpected failure on %s", url, exc_info=True)
                self._finish(url, ERROR, f"{type(exc).__name__}: {exc}")
            finally:
                self.active -= 1
            if self.config.on_progress:
                self.config.on_progress(self.summary(), url)

    def _discover(self, url: str, depth: int) -> None:
        if self.config.max_depth is not None and depth > self.config.max_depth:
            return
        if not self.robots.allowed(url):
            self.state.add(url, depth, SKIPPED, "robots")
        else:
            self.state.add(url, depth)

    def _local_path(self, target: str) -> str | None:
        url = self.scope.normalize(target)
        return self.state.path_for(url) if url and self.scope.contains(url) else None

    async def _process(self, url: str, depth: int) -> None:
        fetched = await fetch_page(self.client, url, self.throttle, self.scope.contains)
        if not fetched.ok:
            status = SKIPPED if fetched.reason in ("non-html", "redirect-external") else ERROR
            self._finish(url, status, fetched.reason)
            return
        base, hrefs = extract_links(fetched.text, fetched.final_url)
        for href in hrefs:
            link = self.scope.normalize(href, base)
            if link and self.scope.contains(link) and not is_non_html(link):
                self._discover(link, depth + 1)
        doc = to_markdown(fetched.text, url)
        if doc is None:
            self._finish(url, SKIPPED, "empty-content")
            return
        path = self.state.path_for(url)
        assert path is not None, url
        doc.body = rewrite_links(doc.body, path, self._local_path)
        write_atomic(self.config.output / path, render(doc, url))
        self._finish(url, DONE)

    def _finish(self, url: str, status: str, reason: str | None = None) -> None:
        if status == ERROR:
            log.warning("error %s: %s", url, reason)
        else:
            log.debug("%s %s %s", status, url, reason or "")
        self.state.finish(url, status, reason)


def write_report(output: Path, start_url: str, summary: Summary) -> Path:
    lines = [
        f"# Crawl report — {start_url}",
        "",
        f"- Saved: {summary.saved}",
        f"- Skipped: {summary.skipped}",
        f"- Errors: {summary.errors}",
        f"- Pending: {summary.pending}",
        "",
    ]
    if summary.problems:
        lines += ["| Status | URL | Reason |", "|---|---|---|"]
        lines += [f"| {status} | {url} | {reason} |" for status, url, reason in summary.problems]
    path = output / REPORT_NAME
    write_atomic(path, "\n".join(lines) + "\n")
    return path


async def crawl(config: Config, transport: httpx.AsyncBaseTransport | None = None) -> Summary:
    scope = Scope(config.start_url)
    state = State(config.state_path, scope.start_url, config.restart)
    try:
        async with httpx.AsyncClient(
            transport=transport,
            follow_redirects=True,
            timeout=config.timeout,
            headers={"user-agent": USER_AGENT},
        ) as client:
            robots = await load_robots(client, f"{scope.scheme}://{scope.host}", USER_AGENT)
            summary = await Crawler(config, client, state, robots, scope).run()
        write_report(config.output, scope.start_url, summary)
        return summary
    finally:
        state.close()


def run(config: Config, transport: httpx.AsyncBaseTransport | None = None) -> Summary:
    return asyncio.run(crawl(config, transport))
