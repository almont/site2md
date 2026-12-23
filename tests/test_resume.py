import sqlite3
from pathlib import Path

import httpx
import pytest

from site2md.crawler import Config, run
from tests.site import make_transport, page

PAGES = {
    "/": page("Home", "<p><a href='/a'>A</a> <a href='/b'>B</a></p>"),
    "/a": page("A", "<p>Page A</p>"),
    "/b": page("B", "<p>Page B</p>"),
}


class Interrupted(BaseException):
    pass


def interrupting(request: httpx.Request) -> httpx.Response:
    raise Interrupted


def config(out: Path, **kw) -> Config:
    return Config(
        **{"start_url": "https://ex.com/", "output": out, "delay": 0, "concurrency": 1, **kw}
    )


def test_rerun_resumes_without_refetching_done_pages(tmp_path: Path) -> None:
    with pytest.raises(Interrupted):
        run(config(tmp_path), transport=make_transport({**PAGES, "/b": interrupting}))
    assert (tmp_path / "ex.com" / "index.md").exists()
    with sqlite3.connect(tmp_path / ".crawl-state.db") as db:
        status = dict(db.execute("SELECT url, status FROM pages"))
    db.close()
    assert status["https://ex.com/"] == "done"
    assert status["https://ex.com/a"] == "done"
    assert status["https://ex.com/b"] == "in_progress"

    requested: list[str] = []
    summary = run(config(tmp_path), transport=make_transport(PAGES, requested))

    assert "/" not in requested
    assert "/a" not in requested
    assert "/b" in requested
    assert (tmp_path / "ex.com" / "b.md").exists()
    assert summary.pending == 0


def test_rerun_with_other_start_url_is_rejected(tmp_path: Path) -> None:
    run(config(tmp_path), transport=make_transport(PAGES))
    other = Config(start_url="https://other.com/", output=tmp_path, delay=0)
    with pytest.raises(ValueError, match="different start URL"):
        run(other, transport=make_transport(PAGES))


def test_restart_crawls_again_from_scratch(tmp_path: Path) -> None:
    run(config(tmp_path), transport=make_transport(PAGES))
    requested: list[str] = []
    run(config(tmp_path, restart=True), transport=make_transport(PAGES, requested))
    assert "/" in requested


def test_no_page_is_fetched_twice(tmp_path: Path) -> None:
    requested: list[str] = []
    run(config(tmp_path, concurrency=4), transport=make_transport(PAGES, requested))
    assert len(requested) == len(set(requested))
    assert {"/", "/a", "/b"} <= set(requested)
