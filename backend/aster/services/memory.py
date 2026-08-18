"""Persistent memory.

A local Mem0-style loop that runs entirely on-device: the resident MLX model
extracts durable facts from a finished exchange, those facts are de-duplicated
against what is already known, and relevant ones are recalled into later
prompts. Every memory is inspectable and editable by the user.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from aster.core.util import fts_query, new_id, utcnow
from aster.db.database import Database

logger = logging.getLogger(__name__)

CATEGORIES = ("identity", "preference", "goal", "project", "relationship", "skill", "fact")

EXTRACTION_SYSTEM = """You extract durable long-term memories about the user from a conversation.

Return ONLY a JSON array. No prose, no code fences.

Each element: {"content": str, "category": one of ["identity","preference","goal","project","relationship","skill","fact"], "confidence": 0.0-1.0}

Rules:
- Record only stable facts about the USER that are useful weeks later.
- Write each memory as a standalone third-person sentence ("Prefers dark mode", "Works as a cardiologist in Boston").
- Ignore transient chatter, one-off questions, task instructions, and anything about the assistant.
- If nothing is worth remembering, return [].
- At most 5 memories.
"""

CONSOLIDATION_SYSTEM = """You maintain a user's memory store. Given an EXISTING memory and a NEW candidate memory, decide:

- "duplicate": the new one adds nothing.
- "update": the new one supersedes/refines the existing one.
- "distinct": they are about different things and both should be kept.

Return ONLY JSON: {"decision": "duplicate"|"update"|"distinct", "merged": "<text if update, else empty>"}
"""


def _parse_json_block(text: str) -> Any:
    """Pull the first JSON value out of model output.

    Small local models like to wrap JSON in prose, fences, or a <think> block.
    """
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    cleaned = re.sub(r"^```(?:json)?|```$", "", cleaned, flags=re.MULTILINE).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    for opener, closer in (("[", "]"), ("{", "}")):
        start, end = cleaned.find(opener), cleaned.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                continue
    return None


class MemoryService:
    def __init__(self, db: Database, settings_store: Any, runtime: Any) -> None:
        self.db = db
        self.settings = settings_store
        self.runtime = runtime
        # Set by ChatService when a user turn begins, so slow background
        # learning releases the GPU instead of delaying the next reply.
        self.preempt: Any = None

    # ------------------------------------------------------------------ CRUD
    def list(self, scope: str = "all", project_id: str | None = None,
             query: str = "", include_inactive: bool = False, limit: int = 500) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_inactive:
            clauses.append("m.active = 1")
        if scope == "global":
            clauses.append("m.scope = 'global'")
        elif scope == "project" and project_id:
            clauses.append("m.project_id = ?")
            params.append(project_id)

        if query.strip():
            match = fts_query(query)
            if not match:
                return []
            clauses.append("m.rowid_i IN (SELECT rowid FROM memories_fts WHERE memories_fts MATCH ?)")
            params.append(match)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.query(
            f"""SELECT m.*, p.name AS project_name FROM memories m
                LEFT JOIN projects p ON p.id = m.project_id
                {where}
                ORDER BY m.pinned DESC, m.updated_at DESC LIMIT ?""",
            (*params, limit),
        )
        return [self._clean(dict(row)) for row in rows]

    @staticmethod
    def _clean(row: dict[str, Any]) -> dict[str, Any]:
        row.pop("rowid_i", None)
        row["pinned"] = bool(row.get("pinned"))
        row["active"] = bool(row.get("active"))
        return row

    def get(self, memory_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM memories WHERE id = ?", (memory_id,))
        return self._clean(dict(row)) if row else None

    def create(self, content: str, *, scope: str = "global", project_id: str | None = None,
               category: str = "fact", source: str = "manual", confidence: float = 1.0,
               source_message_id: str | None = None, pinned: bool = False) -> dict[str, Any]:
        content = content.strip()
        if not content:
            raise ValueError("Memory content cannot be empty.")
        memory_id = new_id("mem")
        now = utcnow()
        if scope != "project":
            project_id = None
        with self.db.write() as connection:
            connection.execute(
                "INSERT INTO memories(id,scope,project_id,content,category,source,source_message_id,"
                "confidence,pinned,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (memory_id, scope, project_id, content,
                 category if category in CATEGORIES else "fact",
                 source, source_message_id, float(confidence), int(pinned), now, now),
            )
        return self.get(memory_id)  # type: ignore[return-value]

    def update(self, memory_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"content", "category", "scope", "project_id", "pinned", "active", "confidence"}
        fields = {k: (int(v) if isinstance(v, bool) else v) for k, v in patch.items() if k in allowed}
        if "scope" in fields and fields["scope"] != "project":
            fields["project_id"] = None
        if fields:
            assignments = ", ".join(f"{key} = ?" for key in fields)
            with self.db.write() as connection:
                connection.execute(
                    f"UPDATE memories SET {assignments}, updated_at = ? WHERE id = ?",
                    (*fields.values(), utcnow(), memory_id),
                )
        return self.get(memory_id)

    def delete(self, memory_id: str) -> None:
        with self.db.write() as connection:
            connection.execute("DELETE FROM memories WHERE id = ?", (memory_id,))

    def clear(self, scope: str = "all", project_id: str | None = None) -> int:
        with self.db.write() as connection:
            if scope == "project" and project_id:
                cursor = connection.execute("DELETE FROM memories WHERE project_id = ?", (project_id,))
            elif scope == "global":
                cursor = connection.execute("DELETE FROM memories WHERE scope = 'global'")
            else:
                cursor = connection.execute("DELETE FROM memories")
            return cursor.rowcount

    def stats(self) -> dict[str, Any]:
        rows = self.db.query(
            "SELECT category, COUNT(*) AS n FROM memories WHERE active = 1 GROUP BY category ORDER BY n DESC"
        )
        total = self.db.query_one("SELECT COUNT(*) FROM memories")[0]
        active = self.db.query_one("SELECT COUNT(*) FROM memories WHERE active = 1")[0]
        pinned = self.db.query_one("SELECT COUNT(*) FROM memories WHERE pinned = 1")[0]
        return {
            "total": total, "active": active, "pinned": pinned,
            "by_category": {row["category"]: row["n"] for row in rows},
        }

    # ---------------------------------------------------------------- recall
    def recall(self, query: str, project_id: str | None = None, limit: int = 6) -> list[dict[str, Any]]:
        """Memories relevant to the current turn: pinned first, then lexical matches."""
        settings = self.settings.section("memory")
        if not settings.get("enabled", True):
            return []
        limit = int(settings.get("recall_limit", limit) or limit)
        scope_sql = "(m.scope = 'global'" + (" OR m.project_id = ?" if project_id else "") + ")"
        params: list[Any] = [project_id] if project_id else []

        pinned = self.db.query(
            f"SELECT m.* FROM memories m WHERE m.active = 1 AND m.pinned = 1 AND {scope_sql} "
            "ORDER BY m.updated_at DESC LIMIT ?",
            (*params, limit),
        )
        results = [self._clean(dict(row)) for row in pinned]

        remaining = limit - len(results)
        match = fts_query(query)
        if remaining > 0 and match:
            exclude = {row["id"] for row in results}
            rows = self.db.query(
                f"""SELECT m.*, bm25(memories_fts) AS rank FROM memories_fts
                    JOIN memories m ON m.rowid_i = memories_fts.rowid
                    WHERE memories_fts MATCH ? AND m.active = 1 AND {scope_sql}
                    ORDER BY rank LIMIT ?""",
                (match, *params, remaining + len(exclude)),
            )
            for row in rows:
                record = self._clean(dict(row))
                if record["id"] not in exclude:
                    results.append(record)
                if len(results) >= limit:
                    break

        if results:
            self._mark_used([r["id"] for r in results])
        return results

    def _mark_used(self, ids: list[str]) -> None:
        with self.db.write() as connection:
            connection.executemany(
                "UPDATE memories SET use_count = use_count + 1, last_used_at = ? WHERE id = ?",
                [(utcnow(), memory_id) for memory_id in ids],
            )

    # -------------------------------------------------------------- learning
    def extract_from_exchange(self, user_text: str, assistant_text: str,
                              project_id: str | None = None,
                              source_message_id: str | None = None) -> list[dict[str, Any]]:
        """Run extraction + consolidation. Called after a reply finishes."""
        settings = self.settings.section("memory")
        if not (settings.get("enabled", True) and settings.get("auto_extract", True)):
            return []
        if self.runtime.loaded_model_id is None:
            return []

        transcript = f"User: {user_text.strip()[:4000]}\n\nAssistant: {assistant_text.strip()[:2000]}"
        raw = self._complete(EXTRACTION_SYSTEM, transcript, max_tokens=400)
        candidates = _parse_json_block(raw)
        if not isinstance(candidates, list):
            logger.debug("Memory extraction produced no JSON array: %r", raw[:200])
            return []

        minimum = float(settings.get("min_confidence", 0.35))
        created: list[dict[str, Any]] = []
        for item in candidates[:5]:
            if self._preempted():
                break
            if not isinstance(item, dict):
                continue
            content = str(item.get("content", "")).strip()
            if len(content) < 8:
                continue
            confidence = float(item.get("confidence", 0.6) or 0.6)
            if confidence < minimum:
                continue
            category = str(item.get("category", "fact"))
            record = self._consolidate(
                content, category, confidence, project_id, source_message_id
            )
            if record:
                created.append(record)
        return created

    def _consolidate(self, content: str, category: str, confidence: float,
                     project_id: str | None, source_message_id: str | None) -> dict[str, Any] | None:
        """Add the memory unless an existing one already covers it."""
        match = fts_query(content)
        neighbours: list[dict[str, Any]] = []
        if match:
            rows = self.db.query(
                """SELECT m.* FROM memories_fts JOIN memories m ON m.rowid_i = memories_fts.rowid
                   WHERE memories_fts MATCH ? AND m.active = 1 ORDER BY bm25(memories_fts) LIMIT 3""",
                (match,),
            )
            neighbours = [dict(row) for row in rows]

        normalized = content.strip().lower().rstrip(".")
        for neighbour in neighbours:
            if neighbour["content"].strip().lower().rstrip(".") == normalized:
                return None  # exact repeat, cheap path before asking the model

        for neighbour in neighbours:
            verdict = _parse_json_block(self._complete(
                CONSOLIDATION_SYSTEM,
                f"EXISTING: {neighbour['content']}\nNEW: {content}",
                max_tokens=200,
            ))
            if not isinstance(verdict, dict):
                continue
            decision = str(verdict.get("decision", "distinct")).lower()
            if decision == "duplicate":
                return None
            if decision == "update":
                merged = str(verdict.get("merged") or content).strip()
                return self.update(neighbour["id"], {"content": merged, "confidence": max(confidence, neighbour["confidence"])})

        return self.create(
            content, scope="project" if project_id else "global", project_id=project_id,
            category=category, source="auto", confidence=confidence,
            source_message_id=source_message_id,
        )

    def _preempted(self) -> bool:
        return bool(self.preempt is not None and self.preempt.is_set())

    def _complete(self, system: str, user: str, max_tokens: int = 300) -> str:
        """Non-streaming helper generation with thinking disabled for speed."""
        if self._preempted():
            return ""
        parts: list[str] = []
        try:
            for chunk in self.runtime.stream(
                [{"role": "system", "content": system}, {"role": "user", "content": user}],
                thinking=False, temperature=0.1, top_p=0.9, max_tokens=max_tokens,
                should_stop=self._preempted,
            ):
                if isinstance(chunk, dict):
                    continue
                if chunk.kind == "content":
                    parts.append(chunk.text)
        except Exception as exc:
            logger.warning("Memory helper generation failed: %s", exc)
            return ""
        return "".join(parts)
