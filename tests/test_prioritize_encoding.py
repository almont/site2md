import logging
from pathlib import Path

import httpx
from click.testing import CliRunner

import site2md.cli as cli
from site2md.crawler import Config, Summary, run
from site2md.urls import normalize, url_to_path
from tests.site import FILLER, make_transport

HTML = {"content-type": "text/html"}


def html(title: str, nav: str, body: str) -> str:
    return (
        f"<html><head><title>{title}</title></head><body><nav>{nav}</nav>"
        f"<main><h1>{title}</h1>{body}<p>{FILLER}</p></main></body></html>"
    )


def crawl(out: Path, pages: dict, requested: list[str] | None = None, **kw) -> Summary:
    config = Config(**{"start_url": "https://ex.com/", "output": out, "delay": 0, **kw})
    return run(config, transport=make_transport(pages, requested))


# --- percent-encoding ------------------------------------------------------------------


def test_encoded_and_literal_accents_normalize_to_the_same_url() -> None:
    encoded = normalize("https://ex.com/wiki/Wikip%C3%A9dia:P%c3%a1gina")
    literal = normalize("https://ex.com/wiki/Wikipédia:Página")
    assert encoded == literal == "https://ex.com/wiki/Wikip%C3%A9dia:P%C3%A1gina"


def test_needlessly_encoded_safe_characters_are_decoded() -> None:
    assert normalize("https://ex.com/%7Euser/a%2Db") == "https://ex.com/~user/a-b"


def test_encoded_slash_stays_encoded() -> None:
    assert normalize("https://ex.com/a%2Fb") == "https://ex.com/a%2Fb"


def test_file_name_keeps_readable_accents() -> None:
    assert url_to_path(normalize("https://ex.com/wiki/Caf%C3%A9")) == "ex.com/wiki/Café.md"


def test_page_linked_in_both_forms_is_fetched_once_and_rewritten(tmp_path: Path) -> None:
    body = (
        "<p>Read about <a href='/wiki/Caf%C3%A9'>coffee</a> and again about "
        "<a href='/wiki/Café'>the same coffee</a> for the full story here.</p>"
    )
    pages = {
        "/": html("Home", "", body),
        "/wiki/Caf%C3%A9": html("Café", "", "<p>Coffee page body text.</p>"),
    }
    requested: list[str] = []
    crawl(tmp_path, pages, requested)
    assert requested.count("/wiki/Caf%C3%A9") == 1
    home = (tmp_path / "ex.com" / "index.md").read_text()
    assert "https://ex.com/wiki/Caf" not in home
    assert "](wiki/Caf%C3%A9.md)" in home


# --- prioritization --------------------------------------------------------------------


def test_main_content_links_are_crawled_before_navigation_links(tmp_path: Path) -> None:
    nav = "".join(f"<a href='/menu{i}'>Menu {i}</a> " for i in range(5))
    body = (
        "<p>The story continues in <a href='/article'>the article</a>, "
        "which tells the rest of it in much more detail.</p>"
    )
    pages: dict = {"/": html("Home", nav, body), "/article": html("Article", nav, "<p>Story.</p>")}
    pages |= {f"/menu{i}": html(f"Menu {i}", nav, "<p>Menu page.</p>") for i in range(5)}
    crawl(tmp_path, pages, max_pages=2)
    saved = sorted(p.name for p in (tmp_path / "ex.com").glob("*.md"))
    assert saved == ["article.md", "index.md"]


def test_navigation_links_are_still_crawled_without_limits(tmp_path: Path) -> None:
    nav = "<a href='/menu'>Menu</a>"
    body = "<p>The story continues in <a href='/article'>the article</a> with more text.</p>"
    pages = {
        "/": html("Home", nav, body),
        "/article": html("Article", "", "<p>Story.</p>"),
        "/menu": html("Menu", "", "<p>Menu page.</p>"),
        "/robots.txt": lambda r: httpx.Response(404),
    }
    summary = crawl(tmp_path, pages)
    assert summary.saved == 3


# --- library warnings ------------------------------------------------------------------


def test_trafilatura_warnings_are_silenced_unless_verbose(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cli, "run", lambda config: Summary())
    CliRunner().invoke(cli.main, ["https://ex.com/", "-o", str(tmp_path)])
    assert logging.getLogger("trafilatura").getEffectiveLevel() > logging.WARNING
    CliRunner().invoke(cli.main, ["https://ex.com/", "-o", str(tmp_path), "-v"])
    assert logging.getLogger("trafilatura").getEffectiveLevel() <= logging.WARNING
