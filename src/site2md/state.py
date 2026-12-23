"""Crawl state in SQLite: queue, deduplication, per-page status and resume (ADR 0002)."""

import posixpath
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from site2md.urls import url_to_path

SCHEMA_VERSION = "3"
CONTENT, NAVIGATION = 0, 1  # queue priority: main-content links go first
PENDING, IN_PROGRESS, DONE, SKIPPED, ERROR = "pending", "in_progress", "done", "skipped", "error"
THIN = "thin-content"  # reason kept on a saved page with almost no text
ALIAS = "alias"  # a URL that redirects to a page stored under another URL
STATUSES = (PENDING, IN_PROGRESS, DONE, SKIPPED, ERROR, ALIAS)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS pages (
  url        TEXT PRIMARY KEY,
  depth      INTEGER NOT NULL,
  status     TEXT NOT NULL,
  reason     TEXT,
  file_path  TEXT UNIQUE,
  alias_of   TEXT,
  priority   INTEGER NOT NULL DEFAULT 1,
  attempts   INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pages_queue ON pages (status, depth, priority);
"""


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class State:
    """One connection, used only from the event loop thread."""

    def __init__(self, db_path: Path, start_url: str, restart: bool = False) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if restart:  # the WAL and shared-memory files must go with the database
            for suffix in ("", "-wal", "-shm", "-journal"):
                db_path.with_name(db_path.name + suffix).unlink(missing_ok=True)
        self.db = sqlite3.connect(db_path)
        # WAL + synchronous=NORMAL: commits do not wait for fsync (slow on some filesystems),
        # and other processes can read the state while a crawl runs. A power loss can drop
        # only the last commits; those pages are simply fetched again on resume.
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = NORMAL")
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
        elif (version := self._meta("schema_version")) != SCHEMA_VERSION:
            self.db.close()
            raise ValueError(
                f"{db_path} was written by another site2md version (state schema {version}, "
                f"expected {SCHEMA_VERSION}); run again with --restart"
            )
        with self.db:  # pages interrupted mid-flight, and pages that failed, are tried again
            self.db.execute(
                "UPDATE pages SET status = ?, reason = NULL WHERE status IN (?, ?)",
                (PENDING, IN_PROGRESS, ERROR),
            )

    def widen_depth(self, max_depth: int | None) -> None:
        """Re-queue the previous run's deepest pages when the depth limit grows, so their
        links (never queued before) are discovered. Records the limit for the next run."""
        stored = self._meta("max_depth")
        with self.db:
            if stored not in (None, "") and (max_depth is None or max_depth > int(stored)):
                self.db.execute(
                    "UPDATE pages SET status = ? WHERE status = ? AND depth = ?",
                    (PENDING, DONE, int(stored)),
                )
            self.db.execute(
                "INSERT OR REPLACE INTO meta VALUES ('max_depth', ?)",
                ("" if max_depth is None else str(max_depth),),
            )

    def _meta(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def close(self) -> None:
        self.db.close()

    def add(self, url: str, depth: int, status: str = PENDING, reason: str | None = None) -> bool:
        """Queue a URL once; returns False if it was already known."""
        with self.db:
            return self._insert(url, depth, status, reason)

    def add_many(
        self,
        entries: Sequence[tuple[str, int, int]],
        skipped: Sequence[tuple[str, int, str]] = (),
    ) -> None:
        """Queue (url, depth, priority) entries and record (url, depth, reason) skips,
        all in a single transaction.

        A pending URL that shows up again with a better priority is moved up the queue.
        """
        with self.db:
            for url, depth, reason in skipped:
                self._insert(url, depth, SKIPPED, reason)
            for url, depth, priority in entries:
                if not self._insert(url, depth, PENDING, None, priority):
                    self.db.execute(
                        "UPDATE pages SET priority = ? WHERE url = ? AND status = ? "
                        "AND priority > ?",
                        (priority, url, PENDING, priority),
                    )

    def _insert(
        self, url: str, depth: int, status: str, reason: str | None, priority: int = NAVIGATION
    ) -> bool:
        if self.db.execute("SELECT 1 FROM pages WHERE url = ?", (url,)).fetchone():
            return False
        path = url_to_path(url) if status in (PENDING, IN_PROGRESS) else None
        stem, ext = posixpath.splitext(path) if path else ("", "")
        n = 1
        while True:
            try:  # a failed statement rolls back alone; the transaction stays open
                self.db.execute(
                    "INSERT INTO pages "
                    "(url, depth, status, reason, file_path, priority, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (url, depth, status, reason, path, priority, _now()),
                )
                return True
            except sqlite3.IntegrityError:  # file_path collision
                n += 1
                path = f"{stem}-{n}{ext}"

    def status_of(self, url: str) -> str | None:
        row = self.db.execute("SELECT status FROM pages WHERE url = ?", (url,)).fetchone()
        return row[0] if row else None

    def make_alias(self, url: str, target: str, depth: int) -> None:
        """Record that `url` is the same page as `target` (it keeps its file path for a stub)."""
        with self.db:
            self._insert(url, depth, ALIAS, None)
            self.db.execute(
                "UPDATE pages SET status = ?, alias_of = ?, reason = NULL, "
                "updated_at = ? WHERE url = ?",
                (ALIAS, target, _now(), url),
            )

    def claim(self) -> tuple[str, int] | None:
        """Take the next pending URL (shallowest, then main content first) and mark it."""
        row = self.db.execute(
            "SELECT url, depth FROM pages WHERE status = ? ORDER BY depth, priority, rowid LIMIT 1",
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

    def take(self, url: str, depth: int) -> bool:
        """Mark a URL as being fetched (new or pending); False if another worker has it."""
        with self.db:
            if self._insert(url, depth, IN_PROGRESS, None):
                self.db.execute("UPDATE pages SET attempts = 1 WHERE url = ?", (url,))
                return True
            return (
                self.db.execute(
                    "UPDATE pages SET status = ?, attempts = attempts + 1, updated_at = ? "
                    "WHERE url = ? AND status = ?",
                    (IN_PROGRESS, _now(), url, PENDING),
                ).rowcount
                == 1
            )

    def finish(self, url: str, status: str, reason: str | None = None) -> None:
        with self.db:
            self.db.execute(
                "UPDATE pages SET status = ?, reason = ?, updated_at = ? WHERE url = ?",
                (status, reason, _now(), url),
            )

    def path_for(self, url: str) -> str | None:
        """File path of a page, following redirect aliases."""
        for _ in range(10):
            row = self.db.execute(
                "SELECT file_path, alias_of FROM pages WHERE url = ?", (url,)
            ).fetchone()
            if row is None or row[1] is None:
                return row[0] if row else None
            url = row[1]
        return None

    def file_paths(self) -> list[tuple[str, str, str]]:
        """(url, file_path, status) for every URL that has a file path assigned."""
        return list(
            self.db.execute("SELECT url, file_path, status FROM pages WHERE file_path IS NOT NULL")
        )

    def aliases(self) -> list[tuple[str, str, str]]:
        """(url, file_path, target_url) for aliases that had a file path assigned."""
        return list(
            self.db.execute(
                "SELECT url, file_path, alias_of FROM pages "
                "WHERE status = ? AND file_path IS NOT NULL",
                (ALIAS,),
            )
        )

    def counts(self) -> dict[str, int]:
        found = dict(self.db.execute("SELECT status, COUNT(*) FROM pages GROUP BY status"))
        return {status: found.get(status, 0) for status in STATUSES}

    def thin(self) -> list[str]:
        """Saved pages with almost no text (probably built by JavaScript)."""
        return [
            row[0]
            for row in self.db.execute(
                "SELECT url FROM pages WHERE status = ? AND reason = ? ORDER BY url",
                (DONE, THIN),
            )
        ]

    def problems(self) -> list[tuple[str, str, str]]:
        """(status, url, reason) for every page that ended in error or was skipped."""
        return list(
            self.db.execute(
                "SELECT status, url, COALESCE(reason, '') FROM pages "
                "WHERE status IN (?, ?) ORDER BY status, url",
                (ERROR, SKIPPED),
            )
        )
