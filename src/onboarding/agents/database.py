"""The SQLite file that holds the durable agent's history, set up for several processes."""

from __future__ import annotations

import fcntl
import sqlite3
import time
from pathlib import Path
from typing import Any

import sqlalchemy as sa

_WRITES = ("INSERT", "UPDATE", "DELETE", "REPLACE", "BEGIN IMMEDIATE")


class _QueuedCursor(sqlite3.Cursor):
    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        self.connection.wait_turn(sql)
        try:
            return super().execute(sql, parameters)
        finally:
            self.connection.end_turn()

    def executemany(self, sql: str, parameters: Any, /) -> sqlite3.Cursor:
        self.connection.wait_turn(sql)
        try:
            return super().executemany(sql, parameters)
        finally:
            self.connection.end_turn()


class QueuedConnection(sqlite3.Connection):
    """Makes writers queue on a lock file before they open a transaction.

    SQLite lets one connection write at a time. The others sleep and look again, up to 100 ms
    apart and in no order, so a restarted worker can wait many seconds behind a busy one.
    `flock` wakes the next writer at once, and the kernel releases it when a process is killed.
    """

    def __init__(self, database: str, *args: Any, **kwargs: Any) -> None:
        super().__init__(database, *args, **kwargs)
        self._turn = open(f"{database}.lock", "a")  # noqa: SIM115 - closed in close()
        self._mine = False

    def cursor(self, factory: Any = _QueuedCursor) -> sqlite3.Cursor:
        return super().cursor(factory)

    def wait_turn(self, sql: str) -> None:
        if not self._mine and sql.lstrip().upper().startswith(_WRITES):
            fcntl.flock(self._turn, fcntl.LOCK_EX)
            self._mine = True

    def end_turn(self) -> None:
        if self._mine and not self.in_transaction:
            self._mine = False
            fcntl.flock(self._turn, fcntl.LOCK_UN)

    def commit(self) -> None:
        super().commit()
        self.end_turn()

    def rollback(self) -> None:
        super().rollback()
        self.end_turn()

    def close(self) -> None:
        super().close()
        self._turn.close()


def _use_wal(connection: sqlite3.Connection, patience: float = 30) -> None:
    """Switching needs the file to itself. SQLite ignores busy_timeout here, so this waits."""
    end = time.monotonic() + patience
    while True:
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError:
            if time.monotonic() > end:
                raise
            time.sleep(0.01)


def open_database(path: Path, synchronous: str = "full", pool: int = 8) -> sa.Engine:
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = sa.create_engine(
        f"sqlite:///{path}",
        connect_args={"factory": QueuedConnection},
        pool_size=pool,
        max_overflow=0,
    )

    @sa.event.listens_for(engine, "connect")
    def configure(connection: sqlite3.Connection, _record: Any) -> None:
        # A write takes the lock when it starts, so two workers cannot both read and then write.
        connection.isolation_level = "IMMEDIATE"
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA foreign_keys = ON")
        _use_wal(connection)
        connection.execute(f"PRAGMA synchronous = {synchronous}")

    return engine
