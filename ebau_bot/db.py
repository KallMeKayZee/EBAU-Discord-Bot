"""SQLite storage: settings, which GitHub events were already posted, panel messages, reports and votes.

One small file in the data folder, so the bot survives restarts and host moves without reposting anything.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seen (key TEXT PRIMARY KEY, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS panels (key TEXT PRIMARY KEY, channel_id INTEGER NOT NULL, message_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS reports (
    thread_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, number INTEGER NOT NULL, author_id INTEGER NOT NULL,
    title TEXT NOT NULL, status TEXT NOT NULL, github_issue INTEGER, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS votes (thread_id INTEGER, user_id INTEGER, value INTEGER, PRIMARY KEY (thread_id, user_id));
CREATE TABLE IF NOT EXISTS gh_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL, key TEXT, ok INTEGER NOT NULL, detail TEXT);
CREATE TABLE IF NOT EXISTS etags (url TEXT PRIMARY KEY, etag TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS warns (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, mod_id INTEGER NOT NULL, reason TEXT NOT NULL,
    at TEXT NOT NULL);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.executescript(SCHEMA)
        self._lock = threading.Lock()
        self._import(path.parent / "import.sql")

    def _import(self, dump: Path) -> None:
        """Moving hosts: a SQL dump named import.sql next to the database is loaded once into an empty database."""
        if not dump.is_file():
            return
        if self._q("SELECT 1 FROM settings LIMIT 1"):
            dump.rename(dump.with_suffix(".sql.skipped"))
            return
        with self._lock:
            self._con.executescript(dump.read_text(encoding="utf-8"))
        dump.rename(dump.with_suffix(".sql.done"))

    def _q(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            return self._con.execute(sql, args).fetchall()

    # settings (JSON values)
    def get(self, key: str, default: Any = None) -> Any:
        rows = self._q("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(rows[0][0]) if rows else default

    def set(self, key: str, value: Any) -> None:
        self._q("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value)))

    # events already handled (duplicate prevention)
    def seen(self, key: str) -> bool:
        return bool(self._q("SELECT 1 FROM seen WHERE key=?", (key,)))

    def mark(self, key: str) -> None:
        self._q("INSERT OR IGNORE INTO seen(key,at) VALUES(?,?)", (key, now_iso()))

    def unmark(self, key: str) -> None:
        self._q("DELETE FROM seen WHERE key=?", (key,))

    def seen_count(self) -> int:
        return self._q("SELECT COUNT(*) FROM seen")[0][0]

    # panel messages the builder keeps up to date
    def panel(self, key: str) -> tuple[int, int] | None:
        rows = self._q("SELECT channel_id, message_id FROM panels WHERE key=?", (key,))
        return (rows[0][0], rows[0][1]) if rows else None

    def set_panel(self, key: str, channel_id: int, message_id: int) -> None:
        self._q("INSERT INTO panels(key,channel_id,message_id) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET "
                "channel_id=excluded.channel_id, message_id=excluded.message_id", (key, channel_id, message_id))

    # bug reports and suggestions
    def next_number(self, kind: str) -> int:
        return (self._q("SELECT COALESCE(MAX(number),0) FROM reports WHERE kind=?", (kind,))[0][0]) + 1

    def add_report(self, thread_id: int, kind: str, number: int, author_id: int, title: str, status: str) -> None:
        self._q("INSERT OR REPLACE INTO reports VALUES(?,?,?,?,?,?,NULL,?)",
                (thread_id, kind, number, author_id, title, status, now_iso()))

    def report(self, thread_id: int) -> dict | None:
        rows = self._q("SELECT thread_id,kind,number,author_id,title,status,github_issue FROM reports WHERE thread_id=?",
                       (thread_id,))
        if not rows:
            return None
        keys = ("thread_id", "kind", "number", "author_id", "title", "status", "github_issue")
        return dict(zip(keys, rows[0]))

    def report_by_issue(self, issue: int) -> dict | None:
        rows = self._q("SELECT thread_id FROM reports WHERE github_issue=?", (issue,))
        return self.report(rows[0][0]) if rows else None

    def set_report(self, thread_id: int, **fields: Any) -> None:
        for k, v in fields.items():
            if k in ("status", "github_issue", "title"):
                self._q(f"UPDATE reports SET {k}=? WHERE thread_id=?", (v, thread_id))

    def vote(self, thread_id: int, user_id: int, value: int) -> None:
        if value == 0:
            self._q("DELETE FROM votes WHERE thread_id=? AND user_id=?", (thread_id, user_id))
        else:
            self._q("INSERT INTO votes VALUES(?,?,?) ON CONFLICT(thread_id,user_id) DO UPDATE SET value=excluded.value",
                    (thread_id, user_id, value))

    def user_vote(self, thread_id: int, user_id: int) -> int:
        rows = self._q("SELECT value FROM votes WHERE thread_id=? AND user_id=?", (thread_id, user_id))
        return rows[0][0] if rows else 0

    def tally(self, thread_id: int) -> tuple[int, int]:
        rows = self._q("SELECT SUM(value=1), SUM(value=-1) FROM votes WHERE thread_id=?", (thread_id,))
        return int(rows[0][0] or 0), int(rows[0][1] or 0)

    # GitHub sync log (for /github status)
    def log_gh(self, kind: str, key: str | None, ok: bool, detail: str = "") -> None:
        self._q("INSERT INTO gh_log(at,kind,key,ok,detail) VALUES(?,?,?,?,?)", (now_iso(), kind, key, int(ok), detail[:500]))
        self._q("DELETE FROM gh_log WHERE id < (SELECT MAX(id) - 500 FROM gh_log)")

    def last_gh(self, ok: bool | None = None, kind_prefix: str | None = None, limit: int = 1) -> list[dict]:
        sql, args = "SELECT at,kind,key,ok,detail FROM gh_log WHERE 1=1", []
        if ok is not None:
            sql += " AND ok=?"
            args.append(int(ok))
        if kind_prefix:
            sql += " AND kind LIKE ?"
            args.append(kind_prefix + "%")
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return [dict(zip(("at", "kind", "key", "ok", "detail"), r)) for r in self._q(sql, tuple(args))]

    # HTTP caching for GitHub (ETag)
    def etag(self, url: str) -> tuple[str, str] | None:
        rows = self._q("SELECT etag, body FROM etags WHERE url=?", (url,))
        return (rows[0][0], rows[0][1]) if rows else None

    def set_etag(self, url: str, etag: str, body: str) -> None:
        self._q("INSERT INTO etags VALUES(?,?,?) ON CONFLICT(url) DO UPDATE SET etag=excluded.etag, body=excluded.body",
                (url, etag, body))

    # moderation warnings
    def add_warn(self, user_id: int, mod_id: int, reason: str) -> int:
        self._q("INSERT INTO warns(user_id,mod_id,reason,at) VALUES(?,?,?,?)", (user_id, mod_id, reason, now_iso()))
        return self._q("SELECT COUNT(*) FROM warns WHERE user_id=?", (user_id,))[0][0]

    def warns(self, user_id: int) -> list[tuple[int, int, str, str]]:
        return self._q("SELECT id, mod_id, reason, at FROM warns WHERE user_id=? ORDER BY id", (user_id,))

    def clear_warns(self, user_id: int) -> int:
        n = self._q("SELECT COUNT(*) FROM warns WHERE user_id=?", (user_id,))[0][0]
        self._q("DELETE FROM warns WHERE user_id=?", (user_id,))
        return n
