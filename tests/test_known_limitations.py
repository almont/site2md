"""Resume, normalization, rewriting and fetch limits that were known gaps."""

import asyncio
from pathlib import Path

import httpx

from site2md import fetch
from site2md.crawler import Config, run
from site2md.rewrite import link_targets, rewrite_links
from site2md.state import State
from site2md.urls import normalize
from tests.site import make_transport, page

HTML = {"content-type": "text/html"}


def crawl(out: Path, pages: dict, log: list[str] | None = None, **kw):
    config = Config(start_url="https://ex.com/", output=out, delay=0, **kw)
    return run(config, make_transport(pages, log))


CHAIN = {
    "/": page("Home", "<p>Go on to <a href='/a'>the first page</a> now.</p>"),
    "/a": page("A", "<p>Then see <a href='/b'>the second page</a> as well.</p>"),
    "/b": page("B", "<p>The end of the chain is here.</p>"),
}


def test_resume_with_a_larger_max_depth_discovers_deeper_pages(tmp_path: Path) -> None:
    crawl(tmp_path, CHAIN, max_depth=1)
    assert not (tmp_path / "ex.com" / "b.md").exists()

    crawl(tmp_path, CHAIN, max_depth=2)

    assert (tmp_path / "ex.com" / "b.md").exists()


def test_resume_retries_pages_that_failed(tmp_path: Path) -> None:
    pages = dict(CHAIN, **{"/a": lambda r: httpx.Response(500)})
    failed = ("error", "https://ex.com/a", "HTTP 500")
    assert failed in crawl(tmp_path, pages).problems

    assert failed not in crawl(tmp_path, CHAIN).problems
    assert (tmp_path / "ex.com" / "a.md").exists()


def test_dot_segments_are_removed() -> None:
    assert normalize("https://ex.com/a/./b/../c") == "https://ex.com/a/c"
    assert normalize("https://ex.com/a/..") == "https://ex.com/"
    assert normalize("https://ex.com/../../x/.") == "https://ex.com/x/"


def test_links_inside_code_are_not_rewritten() -> None:
    paths = {"https://ex.com/x": "ex.com/x.md"}
    md = "```\n[a](https://ex.com/x)\n```\nSee `[b](https://ex.com/x)` and [c](https://ex.com/x)."
    out = rewrite_links(md, "ex.com/index.md", paths.get)
    assert out == md.replace("[c](https://ex.com/x)", "[c](x.md)")
    assert link_targets(md) == ["https://ex.com/x"]


def test_links_around_images_are_rewritten() -> None:
    paths = {"https://ex.com/x": "ex.com/x.md"}
    md = "[![logo](https://ex.com/logo.png)](https://ex.com/x)"
    out = rewrite_links(md, "ex.com/index.md", paths.get)
    assert out == "[![logo](https://ex.com/logo.png)](x.md)"


def test_retries_wait_even_with_zero_delay(monkeypatch) -> None:
    monkeypatch.setattr(fetch, "MIN_BACKOFF", 1.0)
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(fetch.asyncio, "sleep", fake_sleep)
    client = httpx.AsyncClient(transport=make_transport({"/": lambda r: httpx.Response(503)}))
    response, reason = asyncio.run(
        fetch.get_with_retries(client, "https://ex.com/", fetch.Throttle(0))
    )
    assert response is None and reason == "HTTP 503"
    assert [w for w in waits if w > 0] == [1.0, 2.0]


def test_oversized_pages_are_skipped(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(fetch, "MAX_BYTES", 1000)
    pages = dict(CHAIN, **{"/a": "<html>" + "x" * 2000 + "</html>"})
    summary = crawl(tmp_path, pages)
    assert ("skipped", "https://ex.com/a", "too-large") in summary.problems


def test_unreachable_site_is_reported_as_unreachable(tmp_path: Path) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    config = Config(start_url="https://ex.com/", output=tmp_path, delay=0)
    summary = run(config, httpx.MockTransport(down))
    assert any("could not be reached" in n for n in summary.notices)
    assert not any("robots" in n for n in summary.notices)


def test_two_redirects_to_the_same_page_fetch_it_once(tmp_path: Path) -> None:
    log: list[str] = []
    to_target = lambda r: httpx.Response(301, headers={"location": "/target"})  # noqa: E731
    pages = {
        "/": page("Home", "<p>Read <a href='/r1'>one</a> and <a href='/r2'>two</a> now.</p>"),
        "/r1": to_target,
        "/r2": to_target,
        "/target": page("Target", "<p>The page both links redirect to.</p>"),
    }
    crawl(tmp_path, pages, log, concurrency=4)
    assert log.count("/target") == 1


def test_take_lets_only_one_worker_have_a_url(tmp_path: Path) -> None:
    state = State(tmp_path / "s.db", "https://ex.com/")
    assert state.take("https://ex.com/t", 1)
    assert not state.take("https://ex.com/t", 1)
    state.close()


def test_compressed_pages_are_decoded_once(tmp_path: Path) -> None:
    import gzip

    body = gzip.compress(CHAIN["/b"].encode())
    gz = {"content-type": "text/html", "content-encoding": "gzip"}
    pages = dict(CHAIN, **{"/b": lambda r: httpx.Response(200, content=body, headers=gz)})
    crawl(tmp_path, pages)
    assert "The end of the chain" in (tmp_path / "ex.com" / "b.md").read_text()
