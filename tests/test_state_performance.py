import sqlite3
from pathlib import Path

import httpx

import site2md.state as state_mod
from site2md.crawler import Config, run
from site2md.state import State
from tests.site import make_transport, page


def test_state_uses_write_ahead_log_without_fsync_per_commit(tmp_path: Path) -> None:
    state = State(tmp_path / "s.db", "https://ex.com/")
    assert state.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert state.db.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
    state.close()


def test_state_can_be_read_while_a_crawl_holds_it(tmp_path: Path) -> None:
    db = tmp_path / "s.db"
    state = State(db, "https://ex.com/")
    state.add_many([(f"https://ex.com/p{i}", 1, 1) for i in range(5)])
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=0.1) as reader:
        assert reader.execute("SELECT COUNT(*) FROM pages").fetchone()[0] == 5
    reader.close()
    state.close()


def test_robots_blocked_links_do_not_cost_a_commit_each(tmp_path: Path, monkeypatch) -> None:
    commits: list[str] = []
    real_connect = sqlite3.connect

    def traced_connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        conn.set_trace_callback(lambda sql: commits.append(sql) if sql == "COMMIT" else None)
        return conn

    monkeypatch.setattr(state_mod.sqlite3, "connect", traced_connect)
    links = "".join(f"<a href='/private/{i}'>secret {i}</a>, " for i in range(30))
    pages = {
        "/": page("Home", f"<p>There are many private pages here: {links} all blocked.</p>"),
        "/robots.txt": lambda r: httpx.Response(200, text="User-agent: *\nDisallow: /private/"),
    }
    run(Config(start_url="https://ex.com/", output=tmp_path, delay=0), make_transport(pages))
    # A handful per page (claim, links, finish, ...), not one per blocked link.
    assert len(commits) < 15


def test_restart_removes_write_ahead_log_files(tmp_path: Path) -> None:
    db = tmp_path / "s.db"
    for suffix in ("-wal", "-shm"):
        (tmp_path / f"s.db{suffix}").write_bytes(b"stale")
    state = State(db, "https://ex.com/", restart=True)
    state.add("https://ex.com/", 0)
    state.close()
    reopened = State(db, "https://ex.com/")
    assert reopened.counts()["pending"] == 1
    reopened.close()
