"""SQLite command log. A lobby is rebuilt by replaying its commands in order."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path

VACUUM_FREE_SHARE = 0.25          # rewrite the file once a quarter of it is free pages


def _dumps(cmd: dict) -> str:
    return json.dumps(cmd, separators=(",", ":"))


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        if Path(self.path).is_file():
            os.chmod(self.path, 0o600)            # it holds every player's seat token
        self.db.execute("PRAGMA journal_mode=WAL")
        # With WAL, NORMAL can lose the last commits on power loss but never corrupts the file,
        # and skips an fsync per command (positions arrive every second per player).
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS lobbies (
              id TEXT PRIMARY KEY, name TEXT, host_name TEXT, host_token TEXT,
              sandbox INTEGER, seed INTEGER, created REAL, clock_t REAL, speed REAL);
            CREATE TABLE IF NOT EXISTS commands (
              lobby TEXT, seq INTEGER, t REAL, pid TEXT, cmd TEXT, PRIMARY KEY (lobby, seq));
            -- a player's devices for lock-screen notifications; not game state, so never replayed
            CREATE TABLE IF NOT EXISTS push_subs (
              endpoint TEXT PRIMARY KEY, lobby TEXT, pid TEXT, p256dh TEXT, auth TEXT, created REAL);
            """
        )
        # lobbies saved before rules were versioned were played under rules 1
        cols = {c[1] for c in self.db.execute("PRAGMA table_info(lobbies)")}
        if "rules" not in cols:
            self.db.execute("ALTER TABLE lobbies ADD COLUMN rules INTEGER NOT NULL DEFAULT 1")
            self.db.commit()
        # Older lobbies have no stored code; they keep the code derived from the lobby id.
        if "code" not in cols:
            self.db.execute("ALTER TABLE lobbies ADD COLUMN code TEXT")
            self.db.commit()

    def create_lobby(self, lid, name, host_name, host_token, sandbox, seed, created, rules: int = 1, code: str | None = None):
        with self.lock:
            self.db.execute("INSERT INTO lobbies (id,name,host_name,host_token,sandbox,seed,created,clock_t,speed,rules,code) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            (lid, name, host_name, host_token, int(sandbox), seed, created, 0.0, 1.0, rules, code))
            self.db.commit()

    def save_clocks(self, clocks: list[tuple[str, float, float]]):
        """(lobby id, clock t, speed) for many lobbies in one transaction."""
        if not clocks:
            return
        with self.lock:
            self.db.executemany("UPDATE lobbies SET clock_t=?, speed=? WHERE id=?",
                                [(t, speed, lid) for lid, t, speed in clocks])
            self.db.commit()

    def append(self, lid, seq, t, pid, cmd, replaces: int | None = None):
        """Log a command; `replaces` names an earlier row it supersedes, removed in the same commit."""
        with self.lock:
            if replaces is not None:
                self.db.execute("DELETE FROM commands WHERE lobby=? AND seq=?", (lid, replaces))
            self.db.execute("INSERT INTO commands VALUES (?,?,?,?,?)", (lid, seq, t, pid, _dumps(cmd)))
            self.db.commit()

    def drop(self, lid, seqs: list[int]):
        """Delete superseded commands in one transaction."""
        if not seqs:
            return
        with self.lock:
            self.db.executemany("DELETE FROM commands WHERE lobby=? AND seq=?", [(lid, s) for s in seqs])
            self.db.commit()

    def vacuum_if_sparse(self) -> bool:
        with self.lock:
            pages = self.db.execute("PRAGMA page_count").fetchone()[0]
            free = self.db.execute("PRAGMA freelist_count").fetchone()[0]
            if pages == 0 or free / pages < VACUUM_FREE_SHARE:
                return False
            self.db.execute("VACUUM")
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            return True

    def lobbies(self):
        with self.lock:
            return self.db.execute("SELECT id,name,host_name,host_token,sandbox,seed,created,clock_t,speed,rules,code "
                                   "FROM lobbies").fetchall()

    def commands(self, lid):
        with self.lock:
            rows = self.db.execute("SELECT seq,t,pid,cmd FROM commands WHERE lobby=? ORDER BY seq", (lid,)).fetchall()
        return [(seq, t, pid, json.loads(c)) for seq, t, pid, c in rows]

    def delete(self, lid):
        with self.lock:
            self.db.execute("DELETE FROM lobbies WHERE id=?", (lid,))
            self.db.execute("DELETE FROM commands WHERE lobby=?", (lid,))
            self.db.execute("DELETE FROM push_subs WHERE lobby=?", (lid,))
            self.db.commit()

    def save_push_sub(self, lid, pid, endpoint, p256dh, auth):
        """One row per device: subscribing again (another lobby, a new key) replaces the old row."""
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO push_subs VALUES (?,?,?,?,?,?)",
                            (endpoint, lid, pid, p256dh, auth, time.time()))
            self.db.commit()

    def delete_push_sub(self, endpoint):
        with self.lock:
            self.db.execute("DELETE FROM push_subs WHERE endpoint=?", (endpoint,))
            self.db.commit()

    def push_subs(self):
        with self.lock:
            return self.db.execute("SELECT lobby,pid,endpoint,p256dh,auth FROM push_subs").fetchall()
