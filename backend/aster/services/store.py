"""Repository layer for projects, conversations and messages."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from aster.core.util import fts_query, new_id, utcnow
from aster.db.database import Database


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Store:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---------------------------------------------------------------- projects
    def list_projects(self, include_archived: bool = False) -> list[dict[str, Any]]:
        sql = """
            SELECT p.*,
                   (SELECT COUNT(*) FROM conversations c WHERE c.project_id = p.id AND c.archived = 0) AS conversation_count,
                   (SELECT COUNT(*) FROM documents d WHERE d.project_id = p.id) AS document_count,
                   (SELECT COUNT(*) FROM memories m WHERE m.project_id = p.id AND m.active = 1) AS memory_count
            FROM projects p
            {where}
            ORDER BY p.updated_at DESC
        """.format(where="" if include_archived else "WHERE p.archived = 0")
        return [dict(row) for row in self.db.query(sql)]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        return row_to_dict(self.db.query_one("SELECT * FROM projects WHERE id = ?", (project_id,)))

    def create_project(self, name: str, description: str = "", instructions: str = "", accent: str = "aster") -> dict[str, Any]:
        now = utcnow()
        project_id = new_id("prj")
        with self.db.write() as connection:
            connection.execute(
                "INSERT INTO projects(id,name,description,instructions,accent,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                (project_id, name, description, instructions, accent, now, now),
            )
        return self.get_project(project_id)  # type: ignore[return-value]

    def update_project(self, project_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        fields = {k: v for k, v in patch.items() if k in {"name", "description", "instructions", "accent", "archived"}}
        if fields:
            assignments = ", ".join(f"{key} = ?" for key in fields)
            with self.db.write() as connection:
                connection.execute(
                    f"UPDATE projects SET {assignments}, updated_at = ? WHERE id = ?",
                    (*fields.values(), utcnow(), project_id),
                )
        return self.get_project(project_id)

    def delete_project(self, project_id: str) -> None:
        with self.db.write() as connection:
            connection.execute("DELETE FROM projects WHERE id = ?", (project_id,))

    def touch_project(self, project_id: str | None) -> None:
        if not project_id:
            return
        with self.db.write() as connection:
            connection.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (utcnow(), project_id))

    # ----------------------------------------------------------- conversations
    def list_conversations(self, project_id: str | None = None, scope: str = "all", limit: int = 300) -> list[dict[str, Any]]:
        clauses = ["c.archived = 0"]
        params: list[Any] = []
        if scope == "project":
            clauses.append("c.project_id = ?")
            params.append(project_id)
        elif scope == "inbox":
            clauses.append("c.project_id IS NULL")
        sql = f"""
            SELECT c.*, p.name AS project_name, p.accent AS project_accent,
                   (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
                   (SELECT m.content FROM messages m WHERE m.conversation_id = c.id ORDER BY m.rowid_i DESC LIMIT 1) AS preview
            FROM conversations c LEFT JOIN projects p ON p.id = c.project_id
            WHERE {' AND '.join(clauses)}
            ORDER BY c.pinned DESC, c.updated_at DESC LIMIT ?
        """
        return [dict(row) for row in self.db.query(sql, (*params, limit))]

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        return row_to_dict(self.db.query_one(
            "SELECT c.*, p.name AS project_name FROM conversations c "
            "LEFT JOIN projects p ON p.id = c.project_id WHERE c.id = ?",
            (conversation_id,),
        ))

    def create_conversation(self, project_id: str | None = None, title: str = "New chat",
                            model_id: str | None = None, thinking: bool = False,
                            web_search: bool = False) -> dict[str, Any]:
        now = utcnow()
        conversation_id = new_id("cnv")
        with self.db.write() as connection:
            connection.execute(
                "INSERT INTO conversations(id,project_id,title,model_id,thinking,web_search,created_at,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (conversation_id, project_id, title, model_id, int(thinking), int(web_search), now, now),
            )
        self.touch_project(project_id)
        return self.get_conversation(conversation_id)  # type: ignore[return-value]

    def update_conversation(self, conversation_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"title", "model_id", "thinking", "web_search", "pinned", "archived", "project_id"}
        fields = {k: (int(v) if isinstance(v, bool) else v) for k, v in patch.items() if k in allowed}
        if fields:
            assignments = ", ".join(f"{key} = ?" for key in fields)
            with self.db.write() as connection:
                connection.execute(
                    f"UPDATE conversations SET {assignments}, updated_at = ? WHERE id = ?",
                    (*fields.values(), utcnow(), conversation_id),
                )
        return self.get_conversation(conversation_id)

    def touch_conversation(self, conversation_id: str) -> None:
        with self.db.write() as connection:
            connection.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (utcnow(), conversation_id))

    def delete_conversation(self, conversation_id: str) -> None:
        with self.db.write() as connection:
            connection.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    # --------------------------------------------------------------- messages
    def list_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY rowid_i", (conversation_id,)
        )
        messages = []
        for row in rows:
            message = dict(row)
            message.pop("rowid_i", None)
            message["metrics"] = json.loads(message.get("metrics") or "{}")
            message["citations"] = [
                dict(citation) for citation in self.db.query(
                    "SELECT * FROM citations WHERE message_id = ? ORDER BY ordinal", (message["id"],)
                )
            ]
            message["attachments"] = [
                dict(attachment) for attachment in self.db.query(
                    "SELECT * FROM attachments WHERE message_id = ?", (message["id"],)
                )
            ]
            messages.append(message)
        return messages

    def add_message(self, conversation_id: str, role: str, content: str = "", reasoning: str = "",
                    model_id: str | None = None, status: str = "complete",
                    metrics: dict[str, Any] | None = None) -> dict[str, Any]:
        message_id = new_id("msg")
        now = utcnow()
        with self.db.write() as connection:
            connection.execute(
                "INSERT INTO messages(id,conversation_id,role,content,reasoning,model_id,status,metrics,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (message_id, conversation_id, role, content, reasoning, model_id, status,
                 json.dumps(metrics or {}), now),
            )
            connection.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
        return {"id": message_id, "conversation_id": conversation_id, "role": role, "content": content,
                "reasoning": reasoning, "model_id": model_id, "status": status,
                "metrics": metrics or {}, "created_at": now, "citations": [], "attachments": []}

    def update_progress(self, message_id: str, content: str, reasoning: str) -> None:
        """Checkpoint a reply that is still streaming.

        Without this the row stays empty until the turn ends, so a client that
        reconnects mid-reply has nothing to show.
        """
        with self.db.write() as connection:
            connection.execute(
                "UPDATE messages SET content = ?, reasoning = ? WHERE id = ?",
                (content, reasoning, message_id),
            )

    def finalize_message(self, message_id: str, content: str, reasoning: str = "",
                         status: str = "complete", error: str | None = None,
                         metrics: dict[str, Any] | None = None) -> None:
        with self.db.write() as connection:
            connection.execute(
                "UPDATE messages SET content=?, reasoning=?, status=?, error=?, metrics=? WHERE id=?",
                (content, reasoning, status, error, json.dumps(metrics or {}), message_id),
            )

    def delete_message(self, message_id: str) -> None:
        with self.db.write() as connection:
            connection.execute("DELETE FROM messages WHERE id = ?", (message_id,))

    def delete_messages_from(self, conversation_id: str, message_id: str) -> None:
        """Drop a message and everything after it -- used when regenerating."""
        with self.db.write() as connection:
            connection.execute(
                "DELETE FROM messages WHERE conversation_id = ? AND rowid_i >= "
                "(SELECT rowid_i FROM messages WHERE id = ?)",
                (conversation_id, message_id),
            )

    def add_citations(self, message_id: str, citations: list[dict[str, Any]]) -> None:
        if not citations:
            return
        with self.db.write() as connection:
            connection.executemany(
                "INSERT INTO citations(id,message_id,kind,ordinal,title,url,document_id,chunk_id,snippet,score)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                [
                    (new_id("cit"), message_id, c.get("kind", "web"), index, c.get("title", ""),
                     c.get("url"), c.get("document_id"), c.get("chunk_id"),
                     (c.get("snippet") or "")[:1200], float(c.get("score") or 0))
                    for index, c in enumerate(citations)
                ],
            )

    def add_attachment(self, message_id: str, document_id: str | None, filename: str,
                       mime: str, size_bytes: int) -> None:
        with self.db.write() as connection:
            connection.execute(
                "INSERT INTO attachments(id,message_id,document_id,filename,mime,size_bytes,created_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (new_id("att"), message_id, document_id, filename, mime, size_bytes, utcnow()),
            )

    # ----------------------------------------------------------------- search
    def search_messages(self, query: str, limit: int = 40) -> list[dict[str, Any]]:
        match = fts_query(query)
        if not match:
            return []
        rows = self.db.query(
            """
            SELECT m.id, m.conversation_id, m.role, m.created_at,
                   snippet(messages_fts, 0, '<<', '>>', '…', 18) AS snippet,
                   c.title AS conversation_title, p.name AS project_name
            FROM messages_fts
            JOIN messages m ON m.rowid_i = messages_fts.rowid
            JOIN conversations c ON c.id = m.conversation_id
            LEFT JOIN projects p ON p.id = c.project_id
            WHERE messages_fts MATCH ? ORDER BY bm25(messages_fts) LIMIT ?
            """,
            (match, limit),
        )
        return [dict(row) for row in rows]

    def stats(self) -> dict[str, Any]:
        def count(sql: str) -> int:
            row = self.db.query_one(sql)
            return int(row[0]) if row else 0
        return {
            "projects": count("SELECT COUNT(*) FROM projects WHERE archived = 0"),
            "conversations": count("SELECT COUNT(*) FROM conversations WHERE archived = 0"),
            "messages": count("SELECT COUNT(*) FROM messages"),
            "memories": count("SELECT COUNT(*) FROM memories WHERE active = 1"),
            "documents": count("SELECT COUNT(*) FROM documents"),
            "chunks": count("SELECT COUNT(*) FROM chunks"),
        }
