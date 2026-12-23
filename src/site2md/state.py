"""Crawl state in SQLite: queue, deduplication, per-page status and resume (ADR 0002)."""

import posixpath
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from site2md.urls import url_to_path

SCHEMA_VERSION = "1"
PENDING, IN_PROGRESS, DONE, SKIPPED, ERROR = "pending", "in_progress", "done", "skipped", "error"
STATUSES = (PENDING, IN_PROGRESS, DONE, SKIPPED, ERROR)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS pages (
  url        TEXT PRIMARY KEY,
  depth      INTEGER NOT NULL,
  status     TEXT NOT NULL,
  reason     TEXT,
  file_path  TEXT UNIQUE,
  attempts   INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pages_status ON pages (status, depth);
"""


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class State:
    """One connection, used only from the event loop thread."""

    def __init__(self, db_path: Path, start_url: str, restart: bool = False) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if restart:
            db_path.unlink(missing_ok=True)
        self.db = sqlite3.connect(db_path)
        self.db.executescript(_SCHEMA)
        stored = self._meta("start_url")
        if stored is None:
            with self.db:
                self.db.execute("INSERT INTO meta VALUES ('start_url', ?)", (start_url,))
                self.db.execute("INSERT INTO meta VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
        elif stored != start_url:
            self.db.close()
            raise ValueError(
                f"{db_path.parent} holds a crawl with a different start URL ({stored}); "
                "use another output folder or --restart"
            )
        with self.db:  # pages interrupted mid-flight are fetched again
            self.db.execute("UPDATE pages SET status = ? WHERE status = ?", (PENDING, IN_PROGRESS))

    def _meta(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def close(self) -> None:
        self.db.close()

    def add(self, url: str, depth: int, status: str = PENDING, reason: str | None = None) -> bool:
        """Queue a URL once; returns False if it was already known."""
        if self.db.execute("SELECT 1 FROM pages WHERE url = ?", (url,)).fetchone():
            return False
        path = url_to_path(url) if status == PENDING else None
        stem, ext = posixpath.splitext(path) if path else ("", "")
        n = 1
        while True:
            try:
                with self.db:
                    self.db.execute(
                        "INSERT INTO pages (url, depth, status, reason, file_path, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (url, depth, status, reason, path, _now()),
                    )
                return True
            except sqlite3.IntegrityError:  # file_path collision
                n += 1
                path = f"{stem}-{n}{ext}"

    def claim(self) -> tuple[str, int] | None:
        """Take the shallowest pending URL and mark it in progress."""
        row = self.db.execute(
            "SELECT url, depth FROM pages WHERE status = ? ORDER BY depth, rowid LIMIT 1",
            (PENDING,),
        ).fetchone()
        if row is None:
            return None
        with self.db:
            self.db.execute(
                "UPDATE pages SET status = ?, attempts = attempts + 1, updated_at = ? "
                "WHERE url = ?",
                (IN_PROGRESS, _now(), row[0]),
            )
        return row[0], row[1]

    def finish(self, url: str, status: str, reason: str | None = None) -> None:
        with self.db:
            self.db.execute(
                "UPDATE pages SET status = ?, reason = ?, updated_at = ? WHERE url = ?",
                (status, reason, _now(), url),
            )

    def path_for(self, url: str) -> str | None:
        row = self.db.execute("SELECT file_path FROM pages WHERE url = ?", (url,)).fetchone()
        return row[0] if row else None

    def counts(self) -> dict[str, int]:
        found = dict(self.db.execute("SELECT status, COUNT(*) FROM pages GROUP BY status"))
        return {status: found.get(status, 0) for status in STATUSES}

    def problems(self) -> list[tuple[str, str, str]]:
        """(status, url, reason) for every page that ended in error or was skipped."""
        return list(
            self.db.execute(
                "SELECT status, url, COALESCE(reason, '') FROM pages "
                "WHERE status IN (?, ?) ORDER BY status, url",
                (ERROR, SKIPPED),
            )
        )
