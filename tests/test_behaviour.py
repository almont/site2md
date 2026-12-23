from pathlib import Path

import httpx

from site2md.crawler import Config, Summary, run
from tests.site import SITE, make_transport, page


def crawl(out: Path, pages: dict, requested: list[str] | None = None, **kw) -> Summary:
    config = Config(**{"start_url": "https://ex.com/", "output": out, "delay": 0, **kw})
    return run(config, transport=make_transport(pages, requested))


def md(out: Path, rel: str) -> str:
    return (out / "ex.com" / rel).read_text()


def test_internal_links_become_relative_and_external_stay_absolute(tmp_path: Path) -> None:
    pages = {
        **SITE,
        "/": page(
            "Home",
            "<p>See the <a href='/docs/guide'>guide</a> before you start, then compare with the "
            "<a href='https://other.com/x'>other site</a> and the "
            "<a href='https://sub.ex.com/y'>sub site</a> to learn how everything fits.</p>",
        ),
    }
    crawl(tmp_path, pages)
    home, guide = md(tmp_path, "index.md"), md(tmp_path, "docs/guide.md")
    assert "](docs/guide.md)" in home
    assert "](https://other.com/x)" in home
    assert "](https://sub.ex.com/y)" in home
    assert "](../index.md)" in guide


def test_front_matter_header(tmp_path: Path) -> None:
    crawl(tmp_path, SITE)
    head = md(tmp_path, "docs/guide.md").split("---")[1]
    assert 'title: "Guide"' in head
    assert "source_url: https://ex.com/docs/guide" in head
    assert "fetched_at: " in head


def test_robots_disallowed_pages_are_not_fetched(tmp_path: Path) -> None:
    pages = {
        **SITE,
        "/robots.txt": lambda r: httpx.Response(200, text="User-agent: *\nDisallow: /docs/"),
    }
    requested: list[str] = []
    summary = crawl(tmp_path, pages, requested)
    assert "/docs/guide" not in requested
    assert "](https://ex.com/docs/guide)" in md(tmp_path, "index.md")
    assert ("skipped", "https://ex.com/docs/guide", "robots") in summary.problems


def test_retries_429_then_succeeds(tmp_path: Path) -> None:
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "0"})
        return httpx.Response(200, text=SITE["/docs/guide"], headers={"content-type": "text/html"})

    crawl(tmp_path, {**SITE, "/docs/guide": flaky})
    assert calls["n"] == 2
    assert (tmp_path / "ex.com" / "docs" / "guide.md").exists()


def test_server_errors_are_reported_and_crawl_continues(tmp_path: Path) -> None:
    pages = {
        "/": page("Home", "<p><a href='/broken'>x</a> <a href='/ok'>y</a></p>"),
        "/broken": lambda r: httpx.Response(500),
        "/ok": page("Ok", "<p>fine</p>"),
    }
    requested: list[str] = []
    summary = crawl(tmp_path, pages, requested)
    assert requested.count("/broken") == 3
    assert (tmp_path / "ex.com" / "ok.md").exists()
    assert ("error", "https://ex.com/broken", "HTTP 500") in summary.problems
    assert "https://ex.com/broken" in (tmp_path / "_report.md").read_text()


def test_non_html_resources_are_not_saved(tmp_path: Path) -> None:
    pages = {
        "/": page(
            "Home",
            "<p>Read the <a href='/file.pdf'>printable manual</a> or grab the "
            "<a href='/download'>download</a> when you need the offline copy.</p>",
        ),
        "/download": lambda r: httpx.Response(
            200, content=b"%PDF", headers={"content-type": "application/pdf"}
        ),
    }
    requested: list[str] = []
    summary = crawl(tmp_path, pages, requested)
    assert "/file.pdf" not in requested
    assert ("skipped", "https://ex.com/download", "non-html") in summary.problems
    assert "](https://ex.com/file.pdf)" in md(tmp_path, "index.md")


def test_redirect_to_other_host_is_not_followed_into_output(tmp_path: Path) -> None:
    pages = {
        "/": page("Home", "<p><a href='/away'>away</a></p>"),
        "/away": lambda r: httpx.Response(302, headers={"location": "https://other.com/"}),
    }
    summary = crawl(tmp_path, pages)
    assert ("skipped", "https://ex.com/away", "redirect-external") in summary.problems
    assert not (tmp_path / "other.com").exists()


CHAIN = {
    "/": page("Home", "<p>Continue to <a href='/a'>page a</a> for the next part of the story.</p>"),
    "/a": page("A", "<p>Continue to <a href='/b'>page b</a> for the last part of the story.</p>"),
    "/b": page("B", "<p>end</p>"),
}


def test_max_pages_limits_the_crawl(tmp_path: Path) -> None:
    summary = crawl(tmp_path, CHAIN, max_pages=2)
    assert summary.saved == 2
    assert summary.pending >= 1  # /b, plus menu links of the fixture page
    assert not (tmp_path / "ex.com" / "b.md").exists()


def test_max_depth_limits_the_crawl(tmp_path: Path) -> None:
    requested: list[str] = []
    crawl(tmp_path, CHAIN, requested, max_depth=1)
    assert "/b" not in requested
    assert "](https://ex.com/b)" in md(tmp_path, "a.md")


def test_without_limits_reads_everything(tmp_path: Path) -> None:
    summary = crawl(tmp_path, CHAIN)
    assert (summary.saved, summary.pending) == (3, 0)


def test_unexpected_page_failure_is_reported_not_fatal(tmp_path: Path, monkeypatch) -> None:
    import site2md.crawler as crawler

    real = crawler.to_markdown

    def boom(html: str, url: str):
        if url.endswith("/docs/guide"):
            raise RuntimeError("parser exploded")
        return real(html, url)

    monkeypatch.setattr(crawler, "to_markdown", boom)
    summary = crawl(tmp_path, SITE)
    assert summary.saved == 1
    assert (
        "error",
        "https://ex.com/docs/guide",
        "RuntimeError: parser exploded",
    ) in summary.problems


def test_robots_server_error_disallows_everything(tmp_path: Path) -> None:
    requested: list[str] = []
    pages = {**SITE, "/robots.txt": lambda r: httpx.Response(503)}
    summary = crawl(tmp_path, pages, requested)
    assert requested == ["/robots.txt"] * 3  # retried, then treated as disallowed
    assert summary.saved == 0
