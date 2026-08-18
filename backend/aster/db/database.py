"""SQLite connection management.

Connections are thread-local (sqlite3 objects should not be shared across
threads) but also tracked in a global registry, because operations like
restoring a backup must invalidate connections held by *every* thread, not
just the one running the request.
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

_local = threading.local()
_write_lock = threading.RLock()

# Bumped whenever the underlying database file is replaced. A thread whose
# cached connection predates the current generation reconnects on next use.
_generation = 0
_registry: set[sqlite3.Connection] = set()
_registry_lock = threading.Lock()


def _configure(connection: sqlite3.Connection) -> sqlite3.Connection:
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA synchronous = NORMAL")
    return connection


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        cache = getattr(_local, "connections", None)
        if cache is None:
            cache = _local.connections = {}
        key = str(self.path)
        entry = cache.get(key)
        if entry is not None:
            generation, connection = entry
            if generation == _generation:
                return connection
            cache.pop(key, None)  # stale: the file underneath was swapped out
        connection = _configure(sqlite3.connect(key, check_same_thread=False))
        with _registry_lock:
            _registry.add(connection)
        cache[key] = (_generation, connection)
        return connection

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        with _write_lock:
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        return self.connect().execute(sql, params).fetchall()

    def query_one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        return self.connect().execute(sql, params).fetchone()

    def close_all(self) -> None:
        """Close every connection in every thread and force reconnection."""
        global _generation
        with _registry_lock:
            connections = list(_registry)
            _registry.clear()
            _generation += 1
        for connection in connections:
            try:
                connection.close()
            except Exception:
                pass
        _local.connections = {}
