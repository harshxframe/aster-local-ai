"""Versioned schema migrations.

Each entry is (version, sql). The runner applies anything newer than the
recorded user_version inside a transaction. Never edit a shipped migration --
append a new one, so existing installs can always move forward.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

MIGRATION_1 = """
CREATE TABLE projects (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    description  TEXT NOT NULL DEFAULT '',
    instructions TEXT NOT NULL DEFAULT '',
    accent       TEXT NOT NULL DEFAULT 'aster',
    archived     INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE conversations (
    id            TEXT PRIMARY KEY,
    project_id    TEXT REFERENCES projects(id) ON DELETE CASCADE,
    title         TEXT NOT NULL DEFAULT 'New chat',
    model_id      TEXT,
    thinking      INTEGER NOT NULL DEFAULT 0,
    web_search    INTEGER NOT NULL DEFAULT 0,
    pinned        INTEGER NOT NULL DEFAULT 0,
    archived      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX idx_conversations_project ON conversations(project_id, updated_at DESC);
CREATE INDEX idx_conversations_recent ON conversations(archived, updated_at DESC);

CREATE TABLE messages (
    rowid_i         INTEGER PRIMARY KEY AUTOINCREMENT,
    id              TEXT NOT NULL UNIQUE,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('user','assistant','system')),
    content         TEXT NOT NULL DEFAULT '',
    reasoning       TEXT NOT NULL DEFAULT '',
    model_id        TEXT,
    status          TEXT NOT NULL DEFAULT 'complete',
    error           TEXT,
    metrics         TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL
);
CREATE INDEX idx_messages_conversation ON messages(conversation_id, rowid_i);

-- Full-text index over chat history, used by the global search bar.
CREATE VIRTUAL TABLE messages_fts USING fts5(
    content, content='messages', content_rowid='rowid_i', tokenize='porter unicode61'
);
CREATE TRIGGER messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, content) VALUES (new.rowid_i, new.content);
END;
CREATE TRIGGER messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, content) VALUES ('delete', old.rowid_i, old.content);
END;
CREATE TRIGGER messages_au AFTER UPDATE OF content ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, content) VALUES ('delete', old.rowid_i, old.content);
    INSERT INTO messages_fts(rowid, content) VALUES (new.rowid_i, new.content);
END;

-- Where an assistant answer came from: RAG chunks and web results.
CREATE TABLE citations (
    id          TEXT PRIMARY KEY,
    message_id  TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('document','web','memory')),
    ordinal     INTEGER NOT NULL DEFAULT 0,
    title       TEXT NOT NULL DEFAULT '',
    url         TEXT,
    document_id TEXT,
    chunk_id    TEXT,
    snippet     TEXT NOT NULL DEFAULT '',
    score       REAL NOT NULL DEFAULT 0
);
CREATE INDEX idx_citations_message ON citations(message_id, ordinal);

CREATE TABLE attachments (
    id          TEXT PRIMARY KEY,
    message_id  TEXT REFERENCES messages(id) ON DELETE CASCADE,
    document_id TEXT,
    filename    TEXT NOT NULL,
    mime        TEXT NOT NULL DEFAULT '',
    size_bytes  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE INDEX idx_attachments_message ON attachments(message_id);

CREATE TABLE documents (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES projects(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    filename    TEXT NOT NULL,
    mime        TEXT NOT NULL DEFAULT '',
    size_bytes  INTEGER NOT NULL DEFAULT 0,
    sha256      TEXT NOT NULL DEFAULT '',
    rel_path    TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    error       TEXT,
    char_count  INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE INDEX idx_documents_project ON documents(project_id, created_at DESC);

CREATE TABLE chunks (
    rowid_i     INTEGER PRIMARY KEY AUTOINCREMENT,
    id          TEXT NOT NULL UNIQUE,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    project_id  TEXT,
    ordinal     INTEGER NOT NULL,
    content     TEXT NOT NULL,
    page        INTEGER
);
CREATE INDEX idx_chunks_document ON chunks(document_id, ordinal);
CREATE INDEX idx_chunks_project ON chunks(project_id);

CREATE VIRTUAL TABLE chunks_fts USING fts5(
    content, content='chunks', content_rowid='rowid_i', tokenize='porter unicode61'
);
CREATE TRIGGER chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, content) VALUES (new.rowid_i, new.content);
END;
CREATE TRIGGER chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, content) VALUES ('delete', old.rowid_i, old.content);
END;

CREATE TABLE memories (
    rowid_i           INTEGER PRIMARY KEY AUTOINCREMENT,
    id                TEXT NOT NULL UNIQUE,
    scope             TEXT NOT NULL DEFAULT 'global' CHECK (scope IN ('global','project')),
    project_id        TEXT REFERENCES projects(id) ON DELETE CASCADE,
    content           TEXT NOT NULL,
    category          TEXT NOT NULL DEFAULT 'fact',
    source            TEXT NOT NULL DEFAULT 'auto' CHECK (source IN ('auto','manual')),
    source_message_id TEXT,
    confidence        REAL NOT NULL DEFAULT 0.7,
    pinned            INTEGER NOT NULL DEFAULT 0,
    active            INTEGER NOT NULL DEFAULT 1,
    use_count         INTEGER NOT NULL DEFAULT 0,
    last_used_at      TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX idx_memories_scope ON memories(scope, project_id, active);

CREATE VIRTUAL TABLE memories_fts USING fts5(
    content, content='memories', content_rowid='rowid_i', tokenize='porter unicode61'
);
CREATE TRIGGER memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, content) VALUES (new.rowid_i, new.content);
END;
CREATE TRIGGER memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.rowid_i, old.content);
END;
CREATE TRIGGER memories_au AFTER UPDATE OF content ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.rowid_i, old.content);
    INSERT INTO memories_fts(rowid, content) VALUES (new.rowid_i, new.content);
END;

-- Derived vectors. Rebuildable, so deliberately excluded from backups.
CREATE TABLE embeddings (
    owner_kind TEXT NOT NULL,
    owner_id   TEXT NOT NULL,
    model      TEXT NOT NULL,
    dim        INTEGER NOT NULL,
    vector     BLOB NOT NULL,
    PRIMARY KEY (owner_kind, owner_id)
);

CREATE TABLE settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE model_directories (
    id       TEXT PRIMARY KEY,
    path     TEXT NOT NULL UNIQUE,
    enabled  INTEGER NOT NULL DEFAULT 1
);
"""

MIGRATIONS: list[tuple[int, str]] = [(1, MIGRATION_1)]


def migrate(connection: sqlite3.Connection) -> int:
    current = connection.execute("PRAGMA user_version").fetchone()[0]
    for version, sql in MIGRATIONS:
        if version <= current:
            continue
        connection.executescript(sql)
        connection.execute(f"PRAGMA user_version = {version}")
        connection.commit()
        current = version
    return current


# A table unique to Aster's schema, used to recognise our own database file.
_MARKER_TABLE = "citations"


def ensure_compatible(path: Path) -> Path | None:
    """Move an unrecognised database aside instead of failing to start.

    An earlier prototype wrote a different schema to the same location. Rather
    than crash or destroy it, rename it and begin with a clean database; the
    old file stays on disk so nothing is ever lost.
    """
    if not path.exists():
        return None
    connection = sqlite3.connect(path)
    try:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        connection.close()

    if version > 0 or not tables or _MARKER_TABLE in tables:
        return None

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    archived = path.with_name(f"{path.stem}.legacy-{stamp}{path.suffix}")
    path.rename(archived)
    for sidecar in ("-wal", "-shm"):
        companion = path.with_name(path.name + sidecar)
        if companion.exists():
            companion.rename(archived.with_name(archived.name + sidecar))
    logger.warning("Unrecognised database schema; archived to %s", archived.name)
    return archived
