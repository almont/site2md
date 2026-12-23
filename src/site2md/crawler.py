"""Crawl orchestration: workers fetch pages, discover links and write Markdown."""

import asyncio
import logging
import os
import posixpath
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import httpx

from site2md import __version__
from site2md.convert import Document, render, to_markdown
from site2md.fetch import Throttle, fetch_page
from site2md.links import extract_links
from site2md.rewrite import link_targets, repair_links, rewrite_links
from site2md.robots import Robots, load_robots
from site2md.state import (
    CONTENT,
    DONE,
    ERROR,
    NAVIGATION,
    PENDING,
    SKIPPED,
    THIN,
    State,
)
from site2md.urls import Scope, is_non_html

log = logging.getLogger(__name__)
USER_AGENT = f"site2md/{__version__}"
REPORT_NAME = "_report.md"
THIN_WORDS = 30  # a saved page with fewer words is reported as probably needing JavaScript
_LINK_TARGET = re.compile(r"\]\([^)]*\)")


@dataclass
class Summary:
    saved: int = 0
    skipped: int = 0
    errors: int = 0
    pending: int = 0
    thin: list[str] = field(default_factory=list)
    problems: list[tuple[str, str, str]] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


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


def write_atomic(output: Path, relative: str, text: str) -> Path:
    """Write output/relative atomically; refuses any path that resolves outside output."""
    root = output.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"refusing to write outside the output folder: {relative}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path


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
        self.notices: list[str] = []
        if robots.blocked_reason and not robots.blocked_reason.startswith("HTTP"):
            self.notices.append(
                f"the site could not be reached ({robots.blocked_reason}); nothing was fetched"
            )
        elif robots.blocked_reason:
            self.notices.append(
                f"robots.txt stayed unavailable ({robots.blocked_reason}); "
                "the site was treated as disallowed (RFC 9309) and nothing was fetched"
            )
        state.widen_depth(config.max_depth)
        self._discover(scope.start_url, 0)

    async def run(self) -> Summary:
        workers = [asyncio.create_task(self._worker()) for _ in range(self.config.concurrency)]
        await asyncio.gather(*workers)
        return self.summary()

    def summary(self) -> Summary:
        counts = self.state.counts()
        thin = self.state.thin()
        notices = list(self.notices)
        if thin:
            notices.append(
                f"{len(thin)} saved page(s) have almost no text; they may need JavaScript, "
                "which site2md does not run (see the report)"
            )
        return Summary(
            saved=counts[DONE],
            skipped=counts[SKIPPED],
            errors=counts[ERROR],
            pending=counts[PENDING],
            thin=thin,
            problems=self.state.problems(),
            notices=notices,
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

    def _follow(
        self, location: str, current: str, depth: int, hops: list[str]
    ) -> tuple[str | None, str | None]:
        """Check a redirect hop before it is requested, and take it so no other worker
        fetches the same page at the same time."""
        target = self.scope.normalize(location, current)
        if target is None:
            return None, "bad-redirect"
        if not self.scope.contains(target):
            return target, "redirect-external"
        if not self.robots.allowed(target):
            return target, "robots"
        if target in hops:
            return target, "redirect-loop"
        if not self.state.take(target, depth):
            return target, "duplicate"
        hops.append(target)
        return target, None

    def _local_path(self, target: str) -> str | None:
        url = self.scope.normalize(target)
        return self.state.path_for(url) if url and self.scope.contains(url) else None

    async def _process(self, url: str, depth: int) -> None:
        if not self.robots.allowed(url):  # robots.txt may have changed since discovery
            self._finish(url, SKIPPED, "robots")
            return
        hops = [url]  # the URL, then the redirect targets this worker took

        def follow(location: str, current: str) -> tuple[str | None, str | None]:
            return self._follow(location, current, depth, hops)

        fetched = await fetch_page(self.client, url, self.throttle, follow)
        if not fetched.ok:
            for hop in hops[1:]:  # taken redirect targets share the failure
                self._finish(
                    hop, SKIPPED if self._is_skip(fetched.reason) else ERROR, fetched.reason
                )
            self._fetch_failed(url, depth, fetched.reason, fetched.final_url)
            return
        # A same-host redirect: store the page under its final URL and alias the others.
        final = fetched.final_url
        if final != url:
            for alias in hops[:-1]:
                self.state.make_alias(alias, final, depth)
            url = final
        doc = to_markdown(fetched.text, url)
        # Links kept in the main content go ahead of menu and footer links in the queue.
        in_content = (
            {self.scope.normalize(t, final) for t in link_targets(doc.body)} if doc else set()
        )
        base, hrefs = extract_links(fetched.text, final)
        links = []
        blocked = []
        for href in hrefs:
            link = self.scope.normalize(href, base)
            if not link or not self.scope.contains(link) or is_non_html(link):
                continue
            if self.config.max_depth is not None and depth + 1 > self.config.max_depth:
                continue
            if self.robots.allowed(link):
                links.append((link, depth + 1, CONTENT if link in in_content else NAVIGATION))
            else:
                blocked.append((link, depth + 1, "robots"))
        self.state.add_many(links, blocked)
        if doc is None:
            self._finish(url, SKIPPED, "empty-content")
            return
        path = self.state.path_for(url)
        assert path is not None, url
        doc.body = rewrite_links(doc.body, path, self._local_path)
        write_atomic(self.config.output, path, render(doc, url))
        words = len(_LINK_TARGET.sub("]", doc.body).split())
        self._finish(url, DONE, THIN if words < THIN_WORDS else None)

    def _fetch_failed(self, url: str, depth: int, reason: str, target: str) -> None:
        if reason == "duplicate":
            self.state.make_alias(url, target, depth)
            return
        if reason == "redirect-external" and url == self.scope.start_url:
            self.notices.append(
                f"the start URL redirects to another host ({target}); "
                "run again with that URL to crawl it"
            )
        self._finish(url, SKIPPED if self._is_skip(reason) else ERROR, reason)

    @staticmethod
    def _is_skip(reason: str) -> bool:
        return reason in ("non-html", "redirect-external", "robots", "too-large")

    def _finish(self, url: str, status: str, reason: str | None = None) -> None:
        if status == ERROR:
            log.warning("error %s: %s", url, reason)
        else:
            log.debug("%s %s %s", status, url, reason or "")
        self.state.finish(url, status, reason)


def purge_previous_output(output: Path, db_path: Path, start_url: str) -> int:
    """Delete the files an earlier crawl wrote, as recorded in its state, before --restart.

    Only paths listed in the old state (plus the report) are removed, never anything else,
    and never outside the output folder. Folders left empty are removed too. A folder
    holding the crawl of another start URL is refused (ValueError), deleting nothing.
    """
    if not db_path.exists():
        return 0
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as db:
            stored = db.execute("SELECT value FROM meta WHERE key = 'start_url'").fetchone()
            # Pending pages only had a path reserved; nothing was written for them.
            rows = db.execute(
                "SELECT file_path FROM pages WHERE file_path IS NOT NULL "
                "AND status IN ('done', 'alias', 'in_progress')"
            ).fetchall()
        db.close()
    except sqlite3.Error as exc:
        log.warning("could not read the previous crawl state (%s); keeping old files", exc)
        return 0
    if stored and stored[0] != start_url:
        raise ValueError(
            f"{output} holds a crawl of {stored[0]}; --restart only replaces a crawl of the "
            "same start URL. Use another output folder."
        )
    root = output.resolve()
    removed = 0
    folders: set[Path] = set()
    for relative in [row[0] for row in rows] + [REPORT_NAME]:
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or path == root:
            log.warning("not deleting %s: outside the output folder", relative)
            continue
        for candidate in (path, path.with_name(path.name + ".tmp")):
            if candidate.is_file():
                candidate.unlink()
                removed += candidate == path
                folders.add(candidate.parent)
    for folder in sorted(folders, key=lambda p: len(p.parts), reverse=True):
        while folder != root and folder.is_relative_to(root):
            try:
                folder.rmdir()  # only succeeds when empty
            except OSError:
                break
            folder = folder.parent
    log.debug("--restart removed %d files from the previous crawl", removed)
    return removed


def write_redirect_stubs(output: Path, state: State) -> None:
    """Give redirecting URLs a small .md that links to the page they lead to."""
    for url, path, target in state.aliases():
        target_path = state.path_for(target)
        if target_path is None or not (output / target_path).exists():
            continue
        relative = quote(posixpath.relpath(target_path, posixpath.dirname(path) or "."), safe="/")
        doc = Document(title=f"Redirect to {target}", body=f"Moved to [{target}]({relative}).")
        write_atomic(output, path, render(doc, url))


def repair_saved_links(output: Path, state: State, scope: Scope) -> int:
    """Rewrite the links of every saved page against the files that exist now.

    Links written while their target was still queued point to a file that may never have
    been written (an error, or a stop by --max-pages): those go back to the web URL. Links
    left as web URLs whose page has a file by now become local. Returns files changed.
    """
    rows = state.file_paths()
    url_of = {path: url for url, path, _ in rows}
    existing = {path for path in url_of if (output / path).is_file()}

    def local_path(target: str) -> str | None:
        url = scope.normalize(target)
        return state.path_for(url) if url and scope.contains(url) else None

    changed = 0
    for _, path, status in rows:
        if status != DONE or path not in existing:
            continue
        text = (output / path).read_text(encoding="utf-8")
        _, sep, body = text.partition("\n---\n")  # keep the front matter as it is
        if not sep:
            continue
        fixed = repair_links(body, path, existing.__contains__, url_of.get, local_path)
        if fixed != body:
            write_atomic(output, path, text[: len(text) - len(body)] + fixed)
            changed += 1
    return changed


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
    lines += [f"> **Notice:** {notice}\n" for notice in summary.notices]
    if summary.problems:
        lines += ["| Status | URL | Reason |", "|---|---|---|"]
        lines += [
            f"| {status} | {_cell(url)} | {_cell(reason)} |"
            for status, url, reason in summary.problems
        ]
    if summary.thin:
        lines += ["", "## Pages with almost no text (may need JavaScript)", ""]
        lines += [f"- {url}" for url in summary.thin]
    return write_atomic(output, REPORT_NAME, "\n".join(lines) + "\n")


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


async def crawl(config: Config, transport: httpx.AsyncBaseTransport | None = None) -> Summary:
    scope = Scope(config.start_url)
    if config.restart:
        purge_previous_output(config.output, config.state_path, scope.start_url)
    state = State(config.state_path, scope.start_url, config.restart)
    try:
        async with httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,  # redirects are followed hop by hop in fetch_page
            timeout=config.timeout,
            headers={"user-agent": USER_AGENT},
        ) as client:
            origin = f"{scope.scheme}://{scope.host}"
            robots = await load_robots(client, origin, USER_AGENT, Throttle(config.delay))
            summary = await Crawler(config, client, state, robots, scope).run()
        write_redirect_stubs(config.output, state)
        repair_saved_links(config.output, state, scope)
        write_report(config.output, scope.start_url, summary)
        return summary
    finally:
        state.close()


def run(config: Config, transport: httpx.AsyncBaseTransport | None = None) -> Summary:
    return asyncio.run(crawl(config, transport))
