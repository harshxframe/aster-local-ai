"""Turn orchestration: context assembly, tools, streaming, and learning."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from typing import Any, Iterator

from aster.services.memory import MemoryService
from aster.services.models import MLXRuntime, _friendly_error
from aster.services.rag import RagService
from aster.services.store import Store
from aster.services.websearch import WebSearchDisabled, WebSearchService

logger = logging.getLogger(__name__)

# How often a still-streaming reply is written to the database.
CHECKPOINT_SECONDS = 1.0

IDENTITY = (
    "You are Aster, a personal AI that runs entirely on the user's Mac. "
    "You are precise, warm and direct. Prefer concrete answers over hedging. "
    "Use Markdown: fenced code blocks with a language tag, tables where they help. "
    "Never invent sources or facts. If context is provided below, prefer it over your own recollection, "
    "and say so when the context does not cover the question."
)

TONE_GUIDE = {
    "balanced": "Keep a natural, balanced tone.",
    "concise": "Be brief. Lead with the answer, then only essential detail.",
    "friendly": "Be warm and conversational without being wordy.",
    "direct": "Be blunt and efficient. No filler, no preamble, no flattery.",
    "detailed": "Be thorough and explain your reasoning and trade-offs.",
    "socratic": "Guide with clarifying questions before concluding.",
}

LENGTH_GUIDE = {
    "short": "Default to a few sentences unless asked for more.",
    "balanced": "Match answer length to the complexity of the question.",
    "long": "Give comprehensive answers with structure and examples.",
}

TITLE_SYSTEM = (
    "Write a 2-5 word title for this conversation. "
    "Return only the title: no quotes, no punctuation at the end, no preamble."
)


def _section(title: str, body: str) -> str:
    return f"## {title}\n{body.strip()}\n"


class ChatService:
    def __init__(self, store: Store, runtime: MLXRuntime, memory: MemoryService,
                 rag: RagService, web: WebSearchService, settings_store: Any) -> None:
        self.store = store
        self.runtime = runtime
        self.memory = memory
        self.rag = rag
        self.web = web
        self.settings = settings_store
        self._stops: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        # Set when a new turn starts so slow background learning yields the GPU.
        self._preempt = threading.Event()
        self.memory.preempt = self._preempt

    # ----------------------------------------------------------- cancellation
    def stop(self, conversation_id: str) -> bool:
        with self._lock:
            event = self._stops.get(conversation_id)
        if event:
            event.set()
            return True
        return False

    def is_streaming(self, conversation_id: str) -> bool:
        with self._lock:
            return conversation_id in self._stops

    # -------------------------------------------------------------- prompting
    def build_system_prompt(self, *, project: dict[str, Any] | None) -> str:
        """The stable half of the prompt.

        Retrieved context deliberately lives in the user turn instead, so this
        prefix stays byte-identical across a conversation and the KV cache can
        be reused. Re-processing the prompt is the slowest part of a turn on
        Apple silicon.
        """
        settings = self.settings.all()
        profile = settings.get("profile", {})
        parts = [IDENTITY]

        if profile.get("enabled", True):
            about_lines = []
            for label, key in (("Name", "name"), ("Role", "role"), ("About", "about"),
                               ("Goals", "goals"), ("Preferences", "preferences")):
                value = str(profile.get(key, "")).strip()
                if value:
                    about_lines.append(f"- {label}: {value}")
            if about_lines:
                parts.append(_section("About the user", "\n".join(about_lines)))

            style = [TONE_GUIDE.get(profile.get("tone", "balanced"), ""),
                     LENGTH_GUIDE.get(profile.get("response_length", "balanced"), "")]
            style = [s for s in style if s]
            if style:
                parts.append(_section("Communication style", " ".join(style)))

            custom = str(profile.get("custom_instructions", "")).strip()
            if custom:
                parts.append(_section("User's custom instructions", custom))

        if project:
            header = f"You are working inside the project “{project['name']}”."
            if project.get("description"):
                header += f"\nProject description: {project['description']}"
            parts.append(_section("Project", header))
            if project.get("instructions"):
                parts.append(_section("Project instructions", project["instructions"]))

        return "\n".join(parts).strip()

    @staticmethod
    def build_context_block(memories: list[dict[str, Any]], documents: list[dict[str, Any]],
                            web_results: list[dict[str, Any]]) -> str:
        """Per-turn retrieved context, attached to the user's message."""
        parts: list[str] = []

        if memories:
            lines = "\n".join(f"- {m['content']}" for m in memories)
            parts.append(_section(
                "Remembered about the user",
                lines + "\n\nUse these naturally. Do not recite them back unprompted.",
            ))

        if documents:
            blocks = []
            for index, chunk in enumerate(documents, start=1):
                page = f", p.{chunk['page']}" if chunk.get("page") else ""
                blocks.append(f"[{index}] {chunk['document_title']}{page}\n{chunk['content']}")
            parts.append(_section(
                "From the user's documents",
                "\n\n".join(blocks) + "\n\nCite these as [1], [2] when you use them.",
            ))

        if web_results:
            blocks = []
            for index, result in enumerate(web_results, start=len(documents) + 1):
                body = (result.get("content") or result.get("snippet") or "")[:4000]
                blocks.append(f"[{index}] {result['title']} — {result['url']}\n{body}")
            parts.append(_section(
                "Live web results",
                "\n\n".join(blocks) + "\n\nCite them by their bracketed number, e.g. [1]. Say the information came from the web.",
            ))

        if not parts:
            return ""
        return "<context>\n" + "\n".join(parts).strip() + "\n</context>\n\n"

    def build_history(self, conversation_id: str, limit: int) -> list[dict[str, str]]:
        messages = self.store.list_messages(conversation_id)
        history: list[dict[str, str]] = []
        for message in messages[-limit:]:
            if message["role"] not in ("user", "assistant"):
                continue
            if message["status"] not in ("complete",) or not message["content"].strip():
                continue
            # Reasoning is deliberately not replayed: it bloats context and
            # Qwen's own template expects it to be dropped from history.
            history.append({"role": message["role"], "content": message["content"]})
        return history

    # ------------------------------------------------------------------ turn
    def stream_turn(self, conversation_id: str, *, user_content: str,
                    thinking: bool | None = None, web_search: bool | None = None,
                    attachments: list[dict[str, Any]] | None = None,
                    regenerate_from: str | None = None) -> Iterator[dict[str, Any]]:
        conversation = self.store.get_conversation(conversation_id)
        if conversation is None:
            yield {"type": "error", "message": "Conversation not found."}
            return

        self._preempt.set()  # ask any background learning to stand down
        settings = self.settings.all()
        generation = settings["generation"]
        project = self.store.get_project(conversation["project_id"]) if conversation["project_id"] else None

        use_thinking = conversation["thinking"] if thinking is None else thinking
        use_web = conversation["web_search"] if web_search is None else web_search

        if regenerate_from:
            self.store.delete_messages_from(conversation_id, regenerate_from)
            history_messages = self.store.list_messages(conversation_id)
            user_content = user_content or next(
                (m["content"] for m in reversed(history_messages) if m["role"] == "user"), ""
            )
        elif user_content.strip():
            user_message = self.store.add_message(conversation_id, "user", user_content)
            for attachment in attachments or []:
                self.store.add_attachment(
                    user_message["id"], attachment.get("document_id"), attachment["filename"],
                    attachment.get("mime", ""), int(attachment.get("size_bytes", 0)),
                )
            yield {"type": "user_message", "message": user_message}

        if self.runtime.loaded_model_id is None:
            yield {"type": "error", "message": "No model is loaded. Choose a model to start."}
            return

        assistant = self.store.add_message(
            conversation_id, "assistant", "", model_id=self.runtime.loaded_model_id, status="streaming"
        )
        yield {"type": "start", "message_id": assistant["id"], "model_id": self.runtime.loaded_model_id}

        stop_event = threading.Event()
        with self._lock:
            self._stops[conversation_id] = stop_event

        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        citations: list[dict[str, Any]] = []
        metrics: dict[str, Any] = {}
        finished = False

        try:
            # ---- retrieval -------------------------------------------------
            memories: list[dict[str, Any]] = []
            if settings["memory"].get("enabled", True):
                memories = self.memory.recall(user_content, conversation["project_id"])
                if memories:
                    yield {"type": "memory_recall", "memories": memories}

            document_hits: list[dict[str, Any]] = []
            if settings["rag"].get("enabled", True):
                top_k = int(settings["rag"].get("top_k", 6))
                attached_document_ids = [
                    str(attachment["document_id"])
                    for attachment in attachments or []
                    if attachment.get("document_id")
                ]
                if attached_document_ids:
                    # An attachment is explicit turn-level context: never
                    # replace it with an older document from the same project.
                    document_hits = self.rag.search(
                        user_content, conversation["project_id"], top_k=top_k,
                        document_ids=attached_document_ids,
                    )
                    if not document_hits:
                        document_hits = self.rag.chunks_for_documents(attached_document_ids, top_k)
                else:
                    document_hits = self.rag.search(
                        user_content, conversation["project_id"], top_k=top_k,
                    )
                if document_hits:
                    yield {"type": "documents", "documents": [
                        {"chunk_id": h["chunk_id"], "document_id": h["document_id"],
                         "title": h["document_title"], "page": h["page"], "score": h["score"]}
                        for h in document_hits
                    ]}
                    citations += [
                        {"kind": "document", "title": h["document_title"], "document_id": h["document_id"],
                         "chunk_id": h["chunk_id"], "snippet": h["snippet"], "score": h["score"]}
                        for h in document_hits
                    ]

            # ---- tools -----------------------------------------------------
            web_results: list[dict[str, Any]] = []
            if use_web:
                available, reason = self.web.available()
                if not available:
                    yield {"type": "tool", "name": "web_search", "status": "blocked", "message": reason}
                else:
                    query = user_content.strip()[:400]
                    yield {"type": "tool", "name": "web_search", "status": "running", "query": query}
                    try:
                        found = self.web.search(query)
                        web_results = [r.to_dict() for r in found]
                        yield {"type": "tool", "name": "web_search", "status": "done",
                               "results": [{"title": r["title"], "url": r["url"], "snippet": r["snippet"]}
                                           for r in web_results]}
                        citations += [
                            {"kind": "web", "title": r["title"], "url": r["url"], "snippet": r["snippet"]}
                            for r in web_results
                        ]
                    except (WebSearchDisabled, RuntimeError) as exc:
                        yield {"type": "tool", "name": "web_search", "status": "error", "message": str(exc)}

            # ---- generate ---------------------------------------------------
            system_prompt = self.build_system_prompt(project=project)
            messages = [{"role": "system", "content": system_prompt}]
            messages += self.build_history(conversation_id, int(generation.get("context_messages", 20)))

            context_block = self.build_context_block(memories, document_hits, web_results)
            if context_block and messages and messages[-1]["role"] == "user":
                messages[-1] = {"role": "user", "content": context_block + messages[-1]["content"]}

            self._preempt.clear()
            last_checkpoint = time.monotonic()
            for chunk in self.runtime.stream(
                messages,
                thinking=bool(use_thinking),
                temperature=float(generation.get("temperature", 0.7)),
                top_p=float(generation.get("top_p", 0.95)),
                max_tokens=int(generation.get("max_tokens", 2048)),
                should_stop=stop_event.is_set,
                cache_key=conversation_id,
            ):
                if isinstance(chunk, dict):
                    metrics = chunk
                    continue
                if chunk.kind == "reasoning":
                    reasoning_parts.append(chunk.text)
                    yield {"type": "reasoning", "delta": chunk.text}
                else:
                    content_parts.append(chunk.text)
                    yield {"type": "content", "delta": chunk.text}

                now = time.monotonic()
                if now - last_checkpoint > CHECKPOINT_SECONDS:
                    last_checkpoint = now
                    self.store.update_progress(
                        assistant["id"], "".join(content_parts), "".join(reasoning_parts))

            content = "".join(content_parts).strip()
            reasoning = "".join(reasoning_parts).strip()
            status = "stopped" if stop_event.is_set() else "complete"
            self.store.finalize_message(assistant["id"], content, reasoning, status=status, metrics=metrics)
            if citations:
                self.store.add_citations(assistant["id"], citations)
            self.store.touch_project(conversation["project_id"])

            yield {"type": "done", "message_id": assistant["id"], "status": status,
                   "metrics": metrics, "citations": citations}

            # ---- title -------------------------------------------------------
            if conversation["title"] in ("New chat", "", None) and content:
                title = self._generate_title(user_content, content)
                if title:
                    self.store.update_conversation(conversation_id, {"title": title})
                    yield {"type": "title", "title": title}

            # ---- learn -------------------------------------------------------
            if settings["memory"].get("enabled", True) and settings["memory"].get("auto_extract", True) and content:
                yield {"type": "memory_learning", "status": "running"}
                created = self.memory.extract_from_exchange(
                    user_content, content, conversation["project_id"], assistant["id"]
                )
                yield {"type": "memory_learning", "status": "done", "created": created}

            finished = True
            yield {"type": "end"}
        except Exception as exc:
            logger.exception("Turn failed")
            message = _friendly_error(exc)
            self.store.finalize_message(
                assistant["id"], "".join(content_parts), "".join(reasoning_parts),
                status="error", error=message, metrics=metrics,
            )
            finished = True
            yield {"type": "error", "message": message, "message_id": assistant["id"]}
            yield {"type": "end"}
        finally:
            # Never yield here. If the client disconnects, this generator is
            # closed with GeneratorExit and yielding would raise RuntimeError,
            # stranding the row at status='streaming' forever.
            with self._lock:
                self._stops.pop(conversation_id, None)
            if not finished:
                self.store.finalize_message(
                    assistant["id"], "".join(content_parts), "".join(reasoning_parts),
                    status="stopped", metrics=metrics,
                )

    def _generate_title(self, user_text: str, assistant_text: str) -> str:
        parts: list[str] = []
        try:
            for chunk in self.runtime.stream(
                [{"role": "system", "content": TITLE_SYSTEM},
                 {"role": "user", "content": f"{user_text[:600]}\n\n{assistant_text[:400]}"}],
                thinking=False, temperature=0.2, max_tokens=24,
            ):
                if isinstance(chunk, dict):
                    continue
                if chunk.kind == "content":
                    parts.append(chunk.text)
        except Exception:
            return ""
        title = re.sub(r'^["\'\s]+|["\'\s.]+$', "", "".join(parts).strip().split("\n")[0])
        return title[:80]
