"""Chunking, indexing and project-scoped retrieval.

Retrieval is lexical (SQLite FTS5/BM25) by default so it works with zero
downloads and fully offline. When a local embedding model is configured the
two rankings are fused with Reciprocal Rank Fusion.
"""
from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from typing import Any, Iterable

from aster.core.util import fts_query, new_id, utcnow
from aster.db.database import Database
from aster.services.extract import ExtractionError, extract

logger = logging.getLogger(__name__)

_HEADING = re.compile(r"^(#{1,6})\s+(.+)$")


def _paragraphs(text: str) -> Iterable[tuple[str, str]]:
    """Yield (heading_context, paragraph). Markdown headings become context so
    a chunk lifted out of the middle of a document still says what it's about."""
    heading = ""
    buffer: list[str] = []
    for line in text.splitlines():
        match = _HEADING.match(line.strip())
        if match:
            if buffer:
                yield heading, "\n".join(buffer).strip()
                buffer = []
            heading = match.group(2).strip()
            continue
        if line.strip():
            buffer.append(line)
        elif buffer:
            yield heading, "\n".join(buffer).strip()
            buffer = []
    if buffer:
        yield heading, "\n".join(buffer).strip()


def chunk_text(text: str, size: int = 1200, overlap: int = 180, page: int | None = None) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    current: list[str] = []
    current_len = 0
    current_heading = ""

    def flush() -> None:
        nonlocal current, current_len
        body = "\n\n".join(current).strip()
        if not body:
            current, current_len = [], 0
            return
        content = f"{current_heading}\n\n{body}" if current_heading and current_heading not in body else body
        chunks.append({"content": content, "page": page})
        if overlap > 0 and len(body) > overlap:
            tail = body[-overlap:]
            current, current_len = [tail], len(tail)
        else:
            current, current_len = [], 0

    for heading, paragraph in _paragraphs(text):
        if heading != current_heading and current:
            flush()
        current_heading = heading or current_heading
        # A single oversized paragraph is hard-split rather than dropped.
        while len(paragraph) > size:
            head, paragraph = paragraph[:size], paragraph[size - overlap:]
            current.append(head)
            current_len += len(head)
            flush()
        if current_len + len(paragraph) > size and current:
            flush()
        current.append(paragraph)
        current_len += len(paragraph)
    flush()
    # Keep anything with real content: a short line ("Wi-Fi password: hunter2")
    # can matter as much as a paragraph. Only whitespace/punctuation is dropped.
    return [c for c in chunks if len(re.sub(r"[\W_]+", "", c["content"])) >= 3]


class RagService:
    def __init__(self, db: Database, settings_store: Any, documents_dir: Path) -> None:
        self.db = db
        self.settings = settings_store
        self.documents_dir = documents_dir

    # ---------------------------------------------------------------- ingest
    def store_upload(self, filename: str, data: bytes, project_id: str | None) -> Path:
        digest = hashlib.sha256(data).hexdigest()
        folder = self.documents_dir / (project_id or "_inbox")
        folder.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)[:120] or "document"
        target = folder / f"{digest[:12]}_{safe}"
        if not target.exists():
            target.write_bytes(data)
        return target

    def create_document(self, *, project_id: str | None, filename: str, data: bytes,
                        mime: str = "", title: str | None = None) -> dict[str, Any]:
        path = self.store_upload(filename, data, project_id)
        document_id = new_id("doc")
        rel_path = str(path.relative_to(self.documents_dir))
        with self.db.write() as connection:
            connection.execute(
                "INSERT INTO documents(id,project_id,title,filename,mime,size_bytes,sha256,rel_path,status,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,'pending',?)",
                (document_id, project_id, title or filename, filename, mime, len(data),
                 hashlib.sha256(data).hexdigest(), rel_path, utcnow()),
            )
        return self.index_document(document_id)

    def index_document(self, document_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM documents WHERE id = ?", (document_id,))
        if row is None:
            raise ValueError("Document not found")
        record = dict(row)
        path = self.documents_dir / record["rel_path"]
        rag_settings = self.settings.section("rag")

        with self.db.write() as connection:
            connection.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,))
            connection.execute("UPDATE documents SET status='indexing', error=NULL WHERE id=?", (document_id,))

        try:
            segments = extract(path)
        except ExtractionError as exc:
            with self.db.write() as connection:
                connection.execute("UPDATE documents SET status='failed', error=? WHERE id=?", (str(exc), document_id))
            return self.get_document(document_id)  # type: ignore[return-value]
        except Exception as exc:  # pragma: no cover - unexpected parser crash
            logger.exception("Indexing failed for %s", document_id)
            with self.db.write() as connection:
                connection.execute("UPDATE documents SET status='failed', error=? WHERE id=?", (f"Unexpected error: {exc}", document_id))
            return self.get_document(document_id)  # type: ignore[return-value]

        rows: list[tuple[Any, ...]] = []
        char_count = 0
        ordinal = 0
        for page, text in segments:
            char_count += len(text)
            for chunk in chunk_text(text, int(rag_settings.get("chunk_size", 1200)),
                                    int(rag_settings.get("chunk_overlap", 180)), page):
                rows.append((new_id("chk"), document_id, record["project_id"], ordinal, chunk["content"], chunk["page"]))
                ordinal += 1

        with self.db.write() as connection:
            connection.executemany(
                "INSERT INTO chunks(id,document_id,project_id,ordinal,content,page) VALUES(?,?,?,?,?,?)", rows
            )
            connection.execute(
                "UPDATE documents SET status=?, char_count=?, chunk_count=?, error=NULL WHERE id=?",
                ("ready" if rows else "empty", char_count, len(rows), document_id),
            )
        return self.get_document(document_id)  # type: ignore[return-value]

    # ------------------------------------------------------------------ read
    def get_document(self, document_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM documents WHERE id = ?", (document_id,))
        return dict(row) if row else None

    def list_documents(self, project_id: str | None = None, scope: str = "all") -> list[dict[str, Any]]:
        if scope == "project":
            rows = self.db.query("SELECT * FROM documents WHERE project_id = ? ORDER BY created_at DESC", (project_id,))
        elif scope == "inbox":
            rows = self.db.query("SELECT * FROM documents WHERE project_id IS NULL ORDER BY created_at DESC")
        else:
            rows = self.db.query(
                "SELECT d.*, p.name AS project_name FROM documents d "
                "LEFT JOIN projects p ON p.id = d.project_id ORDER BY d.created_at DESC"
            )
        return [dict(row) for row in rows]

    def document_chunks(self, document_id: str, limit: int = 200) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.query(
            "SELECT id, ordinal, page, content FROM chunks WHERE document_id = ? ORDER BY ordinal LIMIT ?",
            (document_id, limit))]

    def delete_document(self, document_id: str, remove_file: bool = True) -> None:
        record = self.get_document(document_id)
        with self.db.write() as connection:
            connection.execute("DELETE FROM documents WHERE id = ?", (document_id,))
        if record and remove_file:
            path = self.documents_dir / record["rel_path"]
            still_used = self.db.query_one("SELECT 1 FROM documents WHERE rel_path = ?", (record["rel_path"],))
            if path.exists() and not still_used:
                try:
                    path.unlink()
                except OSError:
                    logger.warning("Could not delete %s", path)

    # -------------------------------------------------------------- retrieve
    def search(self, query: str, project_id: str | None = None, top_k: int = 6,
               scope_to_project: bool = True,
               document_ids: list[str] | None = None) -> list[dict[str, Any]]:
        """Search indexed chunks, optionally limiting results to exact documents.

        A chat attachment is an explicit request to use that file. Restricting
        retrieval to its document id prevents similarly worded older files in
        the same project from replacing it in the prompt.
        """
        match = fts_query(query)
        if not match:
            return []
        clauses = ["chunks_fts MATCH ?"]
        params: list[Any] = [match]
        if document_ids is not None:
            if not document_ids:
                return []
            placeholders = ",".join("?" for _ in document_ids)
            clauses.append(f"c.document_id IN ({placeholders})")
            params.extend(document_ids)
        if scope_to_project:
            if project_id:
                clauses.append("c.project_id = ?")
                params.append(project_id)
            else:
                clauses.append("c.project_id IS NULL")
        sql = f"""
            SELECT c.id AS chunk_id, c.document_id, c.content, c.page, c.ordinal,
                   d.title AS document_title, d.filename,
                   bm25(chunks_fts) AS rank
            FROM chunks_fts
            JOIN chunks c ON c.rowid_i = chunks_fts.rowid
            JOIN documents d ON d.id = c.document_id
            WHERE {' AND '.join(clauses)}
            ORDER BY rank LIMIT ?
        """
        rows = [dict(row) for row in self.db.query(sql, (*params, max(1, top_k)))]
        # bm25() is negative, lower is better. Map to a friendly 0..1 score.
        for index, row in enumerate(rows):
            row["score"] = round(1.0 / (1.0 + index), 3)
            row["snippet"] = row["content"][:600]
        return rows

    def chunks_for_documents(self, document_ids: list[str], limit: int = 6) -> list[dict[str, Any]]:
        """Return leading chunks for explicitly attached documents.

        Lexical search cannot retrieve anything from a request like “explain
        this file”. In that case, provide the start of the attached file(s)
        rather than silently falling back to unrelated project documents.
        """
        if not document_ids:
            return []
        placeholders = ",".join("?" for _ in document_ids)
        rows = self.db.query(
            f"""
            SELECT c.id AS chunk_id, c.document_id, c.content, c.page, c.ordinal,
                   d.title AS document_title, d.filename
            FROM chunks c
            JOIN documents d ON d.id = c.document_id
            WHERE c.document_id IN ({placeholders})
            ORDER BY d.created_at DESC, c.ordinal ASC
            LIMIT ?
            """,
            (*document_ids, max(1, limit)),
        )
        result = [dict(row) for row in rows]
        for index, row in enumerate(result):
            row["score"] = round(1.0 / (1.0 + index), 3)
            row["snippet"] = row["content"][:600]
        return result
