import sqlite3
from pathlib import Path

from site2md.crawler import Config, run
from tests.site import make_transport, page

V1 = {
    "/": page("Home", "<p>Read the <a href='/old/page'>old page</a> for the whole story.</p>"),
    "/old/page": page("Old", "<p>Old content.</p>"),
}
V2 = {"/": page("Home", "<p>Nothing else to read on this site anymore, sorry.</p>")}


def crawl(out: Path, pages: dict, **kw) -> None:
    run(Config(start_url="https://ex.com/", output=out, delay=0, **kw), make_transport(pages))


def test_restart_removes_markdown_files_from_the_previous_crawl(tmp_path: Path) -> None:
    crawl(tmp_path, V1)
    old = tmp_path / "ex.com" / "old" / "page.md"
    assert old.exists()

    crawl(tmp_path, V2, restart=True)

    assert not old.exists()
    assert not old.parent.exists()  # emptied folders go too
    assert (tmp_path / "ex.com" / "index.md").exists()
    assert (tmp_path / "_report.md").exists()


def test_restart_keeps_files_it_did_not_create(tmp_path: Path) -> None:
    crawl(tmp_path, V1)
    notes = tmp_path / "notes.md"
    notes.write_text("mine")
    beside = tmp_path / "ex.com" / "old" / "my-notes.txt"
    beside.write_text("mine too")

    crawl(tmp_path, V2, restart=True)

    assert notes.read_text() == "mine"
    assert beside.read_text() == "mine too"
    assert not (tmp_path / "ex.com" / "old" / "page.md").exists()


def test_restart_never_deletes_outside_the_output_folder(tmp_path: Path) -> None:
    out = tmp_path / "out"
    crawl(out, V1)
    outside = tmp_path / "outside.md"
    outside.write_text("keep")
    with sqlite3.connect(out / ".crawl-state.db") as db:
        db.execute("UPDATE pages SET file_path = '../outside.md' WHERE url = 'https://ex.com/'")
    db.close()

    crawl(out, V2, restart=True)

    assert outside.read_text() == "keep"


def test_restart_without_previous_state_works(tmp_path: Path) -> None:
    crawl(tmp_path, V2, restart=True)
    assert (tmp_path / "ex.com" / "index.md").exists()


def test_restart_with_unreadable_state_still_starts_over(tmp_path: Path) -> None:
    (tmp_path / ".crawl-state.db").write_bytes(b"not a database")
    crawl(tmp_path, V2, restart=True)
    assert (tmp_path / "ex.com" / "index.md").exists()


def test_plain_resume_keeps_existing_files(tmp_path: Path) -> None:
    crawl(tmp_path, V1)
    crawl(tmp_path, V2)  # no --restart: done pages stay as they are
    assert (tmp_path / "ex.com" / "old" / "page.md").exists()


def test_restart_keeps_user_file_at_a_path_reserved_for_a_pending_page(tmp_path: Path) -> None:
    crawl(tmp_path, V1, max_pages=1)  # /old/page is discovered but stays pending
    reserved = tmp_path / "ex.com" / "old" / "page.md"
    reserved.parent.mkdir(parents=True)
    reserved.write_text("user file")

    crawl(tmp_path, V2, restart=True)

    assert reserved.read_text() == "user file"


def test_restart_refuses_a_folder_holding_another_sites_crawl(tmp_path: Path) -> None:
    crawl(tmp_path, V1)
    old = tmp_path / "ex.com" / "old" / "page.md"

    try:
        run(
            Config(start_url="https://other.com/", output=tmp_path, delay=0, restart=True),
            make_transport(V2),
        )
    except ValueError as exc:
        assert "https://ex.com/" in str(exc)
    else:
        raise AssertionError("expected ValueError")

    assert old.exists()  # nothing of the other crawl was deleted
