"""Regression tests for the important findings of the stack review."""

import asyncio
import sqlite3
import time
from pathlib import Path

import httpx
import pytest
from click.testing import CliRunner

from site2md import crawler as crawler_mod
from site2md.cli import main
from site2md.crawler import Config, Summary, run, write_atomic
from site2md.fetch import Throttle, _retry_after
from site2md.state import State
from tests.site import SITE, make_transport, page

HTML = {"content-type": "text/html"}


def crawl(out: Path, pages: dict, requested: list[str] | None = None, **kw) -> Summary:
    config = Config(**{"start_url": "https://ex.com/", "output": out, "delay": 0, **kw})
    return run(config, transport=make_transport(pages, requested))


# --- redirects -------------------------------------------------------------------------


def test_external_redirect_target_is_never_requested(tmp_path: Path) -> None:
    seen_hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.append(request.url.host)
        if request.url.path == "/away":
            return httpx.Response(302, headers={"location": "https://other.com/x"})
        if request.url.path == "/":
            body = "<p>Go <a href='/away'>away</a> for the rest of this long story.</p>"
            return httpx.Response(200, text=page("Home", body), headers=HTML)
        return httpx.Response(404)

    config = Config(start_url="https://ex.com/", output=tmp_path, delay=0)
    summary = run(config, transport=httpx.MockTransport(handler))
    assert "other.com" not in seen_hosts
    assert ("skipped", "https://ex.com/away", "redirect-external") in summary.problems


def test_start_url_redirecting_to_other_host_gives_a_hint(tmp_path: Path) -> None:
    pages = {"/": lambda r: httpx.Response(301, headers={"location": "https://www.ex.com/"})}
    summary = crawl(tmp_path, pages)
    assert any("https://www.ex.com/" in notice for notice in summary.notices)


def test_same_host_redirect_is_saved_once_and_links_point_to_it(tmp_path: Path) -> None:
    pages = {
        "/": page(
            "Home",
            "<p>Read <a href='/docs'>the docs</a> and also <a href='/docs/'>the same docs</a> "
            "because both links lead to one single page in the end.</p>",
        ),
        "/docs": lambda r: httpx.Response(301, headers={"location": "/docs/"}),
        "/docs/": page("Docs", "<p>Docs body with <a href='rel'>a relative link</a> inside.</p>"),
        "/docs/rel": page("Rel", "<p>Relative target page.</p>"),
    }
    requested: list[str] = []
    crawl(tmp_path, pages, requested)
    assert requested.count("/docs/") == 1
    assert "/docs/rel" in requested  # resolved against the final URL
    # Links rewritten before the redirect was known still land on the real page.
    stub = (tmp_path / "ex.com" / "docs.md").read_text()
    assert "source_url: https://ex.com/docs" in stub
    assert "](docs/index.md)" in stub
    assert (tmp_path / "ex.com" / "docs" / "index.md").exists()


def test_redirect_into_robots_disallowed_path_is_not_followed(tmp_path: Path) -> None:
    pages = {
        **SITE,
        "/robots.txt": lambda r: httpx.Response(200, text="User-agent: *\nDisallow: /private"),
        "/docs/guide": lambda r: httpx.Response(302, headers={"location": "/private/x"}),
    }
    requested: list[str] = []
    summary = crawl(tmp_path, pages, requested)
    assert "/private/x" not in requested
    assert ("skipped", "https://ex.com/docs/guide", "robots") in summary.problems


# --- robots ----------------------------------------------------------------------------


def test_transient_robots_failure_is_retried(tmp_path: Path) -> None:
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] == 1 else httpx.Response(200, text="")

    summary = crawl(tmp_path, {**SITE, "/robots.txt": flaky})
    assert calls["n"] == 2
    assert summary.saved == 2


def test_robots_blocking_is_reported(tmp_path: Path) -> None:
    summary = crawl(tmp_path, {**SITE, "/robots.txt": lambda r: httpx.Response(503)})
    assert any("robots.txt" in notice for notice in summary.notices)
    assert "robots.txt" in (tmp_path / "_report.md").read_text()
    result = CliRunner().invoke(main, ["--help"])
    assert result.exit_code == 0


def test_resume_applies_current_robots_to_pending_pages(tmp_path: Path) -> None:
    db = tmp_path / ".crawl-state.db"
    state = State(db, "https://ex.com/")
    state.add("https://ex.com/", 0)
    state.add("https://ex.com/docs/guide", 1)
    state.close()
    pages = {
        **SITE,
        "/robots.txt": lambda r: httpx.Response(200, text="User-agent: *\nDisallow: /docs/"),
    }
    requested: list[str] = []
    crawl(tmp_path, pages, requested)
    assert "/docs/guide" not in requested


def test_crawl_delay_wins_over_smaller_delay(tmp_path: Path, monkeypatch) -> None:
    delays: list[float] = []
    real = crawler_mod.Throttle

    def spy(delay: float) -> Throttle:
        delays.append(delay)
        return real(0)

    monkeypatch.setattr(crawler_mod, "Throttle", spy)
    robots = lambda r: httpx.Response(200, text="User-agent: *\nCrawl-delay: 2")  # noqa: E731
    crawl(tmp_path, {**SITE, "/robots.txt": robots}, delay=0.5)
    assert delays[-1] == 2.0


# --- retries and throttle --------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "expected"),
    [("3", 3.0), ("999", 60.0), ("-5", 0.0), ("nan", None), ("soon", None), (None, None)],
)
def test_retry_after_seconds(header: str | None, expected: float | None) -> None:
    headers = {"retry-after": header} if header is not None else {}
    assert _retry_after(httpx.Response(429, headers=headers)) == expected


def test_retry_after_http_date() -> None:
    later = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(time.time() + 10))
    value = _retry_after(httpx.Response(503, headers={"retry-after": later}))
    assert value is not None and 5 <= value <= 11


def test_exhausted_retries_keep_the_reason(tmp_path: Path) -> None:
    pages = {**SITE, "/docs/guide": lambda r: httpx.Response(503)}
    requested: list[str] = []
    summary = crawl(tmp_path, pages, requested)
    assert requested.count("/docs/guide") == 3
    assert ("error", "https://ex.com/docs/guide", "HTTP 503") in summary.problems


def test_throttle_spaces_requests_across_workers() -> None:
    async def scenario() -> list[float]:
        throttle = Throttle(0.05)
        stamps: list[float] = []

        async def worker() -> None:
            await throttle.wait()
            stamps.append(time.monotonic())

        await asyncio.gather(*(worker() for _ in range(4)))
        return sorted(stamps)

    stamps = asyncio.run(scenario())
    gaps = [b - a for a, b in zip(stamps, stamps[1:], strict=False)]
    assert all(gap >= 0.045 for gap in gaps)


# --- state -----------------------------------------------------------------------------


def test_state_with_other_schema_version_is_rejected(tmp_path: Path) -> None:
    db = tmp_path / ".crawl-state.db"
    State(db, "https://ex.com/").close()
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE meta SET value = '0' WHERE key = 'schema_version'")
    conn.close()
    with pytest.raises(ValueError, match="--restart"):
        State(db, "https://ex.com/")


def test_colliding_file_paths_get_distinct_files(tmp_path: Path) -> None:
    pages = {
        "/": page(
            "Home",
            "<p>Compare <a href='/a'>page a</a> with <a href='/a.html'>page a html</a> "
            "since both names map to the very same markdown file name.</p>",
        ),
        "/a": page("A", "<p>Plain A.</p>"),
        "/a.html": page("A html", "<p>Html A.</p>"),
    }
    summary = crawl(tmp_path, pages)
    assert summary.saved == 3
    assert (tmp_path / "ex.com" / "a.md").exists()
    assert (tmp_path / "ex.com" / "a-2.md").exists()


def test_links_of_one_page_are_stored_in_one_transaction(tmp_path: Path) -> None:
    state = State(tmp_path / "s.db", "https://ex.com/")
    commits: list[int] = []
    state.db.set_trace_callback(lambda sql: commits.append(1) if sql == "COMMIT" else None)
    state.add_many([(f"https://ex.com/p{i}", 1, 1) for i in range(50)])
    assert len(commits) == 1
    assert state.counts()["pending"] == 50


# --- CLI and output safety -------------------------------------------------------------


def test_bad_option_exits_with_1() -> None:
    result = CliRunner().invoke(main, ["https://ex.com/", "--concurrency", "0"])
    assert result.exit_code == 1


def test_write_atomic_refuses_paths_outside_output(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        write_atomic(tmp_path / "out", "../escape.md", "x")
    assert not (tmp_path / "escape.md").exists()
