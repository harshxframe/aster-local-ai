"""Aster local API.

Binds to 127.0.0.1 only. Nothing here reaches the network unless the user has
switched on both the privacy master toggle and a specific tool.
"""
from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from aster.core.config import BACKUP_FORMAT_VERSION, SCHEMA_VERSION, get_settings
from aster.core.context import AppContext
from aster.services import backups as backup_service
from aster.services.extract import SUPPORTED_SUFFIXES
from aster.services.models import discover_models
from aster.services.websearch import WebSearchDisabled

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("aster")

context: AppContext = None  # type: ignore[assignment]


@asynccontextmanager
async def lifespan(app: FastAPI):
    global context
    context = AppContext()
    logger.info("Aster data directory: %s", context.settings.data_dir)
    if context.archived_legacy_db:
        logger.warning("Archived an unrecognised database as %s", context.archived_legacy_db.name)
    context.autoload_default_model()
    yield
    context.close()


app = FastAPI(title="Aster", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "aster://localhost", "null"],
    allow_methods=["*"], allow_headers=["*"],
)


def ctx() -> AppContext:
    if context is None:  # pragma: no cover
        raise HTTPException(503, "Starting up")
    return context


# --------------------------------------------------------------------- models
class ModelLoad(BaseModel):
    model_id: str
    set_default: bool = True


@app.get("/v1/health")
def health(c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return {
        "ok": True, "app": "Aster", "schema_version": SCHEMA_VERSION,
        "backup_format_version": BACKUP_FORMAT_VERSION,
        "data_dir": str(c.settings.data_dir), "runtime": c.runtime.status(),
        "memory": c.runtime.memory(),
    }


@app.get("/v1/models")
def list_models(c: AppContext = Depends(ctx)) -> dict[str, Any]:
    models = discover_models(c.db)
    status = c.runtime.status()
    for model in models:
        model["loaded"] = model["id"] == status["model_id"]
    directories = [dict(row) for row in c.db.query("SELECT * FROM model_directories ORDER BY path")]
    return {"models": models, "runtime": status, "directories": directories}


@app.post("/v1/models/load")
def load_model(payload: ModelLoad, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    info = next((m for m in discover_models(c.db) if m["id"] == payload.model_id), None)
    if info is None:
        raise HTTPException(404, "Model not found in any configured directory.")
    try:
        status = c.runtime.load(payload.model_id, info)
    except Exception as exc:
        raise HTTPException(500, f"Could not load model: {exc}") from exc
    if payload.set_default:
        c.config.update("generation", {"default_model_id": payload.model_id})
    return status


@app.post("/v1/models/unload")
def unload_model(c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return c.runtime.unload()


class DirectoryInput(BaseModel):
    path: str


@app.post("/v1/models/directories")
def add_directory(payload: DirectoryInput, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    from aster.core.util import new_id
    path = Path(payload.path).expanduser()
    if not path.is_dir():
        raise HTTPException(400, "That folder does not exist.")
    with c.db.write() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO model_directories(id,path,enabled) VALUES(?,?,1)",
            (new_id("dir"), str(path)),
        )
    return list_models(c)


@app.delete("/v1/models/directories/{directory_id}")
def remove_directory(directory_id: str, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    with c.db.write() as connection:
        connection.execute("DELETE FROM model_directories WHERE id = ?", (directory_id,))
    return list_models(c)


# ------------------------------------------------------------------- projects
class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    instructions: str = ""
    accent: str = "aster"


class ProjectPatch(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    instructions: Optional[str] = None
    accent: Optional[str] = None
    archived: Optional[bool] = None


@app.get("/v1/projects")
def list_projects(include_archived: bool = False, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return {"projects": c.store.list_projects(include_archived)}


@app.post("/v1/projects", status_code=201)
def create_project(payload: ProjectInput, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return c.store.create_project(payload.name, payload.description, payload.instructions, payload.accent)


@app.get("/v1/projects/{project_id}")
def get_project(project_id: str, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    project = c.store.get_project(project_id)
    if project is None:
        raise HTTPException(404, "Project not found")
    project["conversations"] = c.store.list_conversations(project_id, scope="project")
    project["documents"] = c.rag.list_documents(project_id, scope="project")
    project["memories"] = c.memory.list(scope="project", project_id=project_id)
    return project


@app.patch("/v1/projects/{project_id}")
def update_project(project_id: str, payload: ProjectPatch, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    updated = c.store.update_project(project_id, payload.model_dump(exclude_none=True))
    if updated is None:
        raise HTTPException(404, "Project not found")
    return updated


@app.delete("/v1/projects/{project_id}", status_code=204)
def delete_project(project_id: str, c: AppContext = Depends(ctx)) -> None:
    c.store.delete_project(project_id)


# -------------------------------------------------------------- conversations
class ConversationInput(BaseModel):
    project_id: Optional[str] = None
    title: str = "New chat"
    model_id: Optional[str] = None
    thinking: bool = False
    web_search: bool = False


class ConversationPatch(BaseModel):
    title: Optional[str] = None
    model_id: Optional[str] = None
    thinking: Optional[bool] = None
    web_search: Optional[bool] = None
    pinned: Optional[bool] = None
    archived: Optional[bool] = None
    project_id: Optional[str] = None


@app.get("/v1/conversations")
def list_conversations(project_id: Optional[str] = None, scope: str = "all",
                       c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return {"conversations": c.store.list_conversations(project_id, scope)}


@app.post("/v1/conversations", status_code=201)
def create_conversation(payload: ConversationInput, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    generation = c.config.section("generation")
    return c.store.create_conversation(
        payload.project_id, payload.title,
        payload.model_id or c.runtime.loaded_model_id or generation.get("default_model_id"),
        payload.thinking or bool(generation.get("default_thinking")), payload.web_search,
    )


@app.get("/v1/conversations/{conversation_id}")
def get_conversation(conversation_id: str, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    conversation = c.store.get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(404, "Conversation not found")
    conversation["messages"] = c.store.list_messages(conversation_id)
    conversation["streaming"] = c.chat.is_streaming(conversation_id)
    return conversation


@app.patch("/v1/conversations/{conversation_id}")
def update_conversation(conversation_id: str, payload: ConversationPatch,
                        c: AppContext = Depends(ctx)) -> dict[str, Any]:
    updated = c.store.update_conversation(conversation_id, payload.model_dump(exclude_none=True))
    if updated is None:
        raise HTTPException(404, "Conversation not found")
    return updated


@app.delete("/v1/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, c: AppContext = Depends(ctx)) -> None:
    c.store.delete_conversation(conversation_id)


@app.delete("/v1/messages/{message_id}", status_code=204)
def delete_message(message_id: str, c: AppContext = Depends(ctx)) -> None:
    c.store.delete_message(message_id)


# ----------------------------------------------------------------------- chat
class ChatInput(BaseModel):
    content: str = ""
    thinking: Optional[bool] = None
    web_search: Optional[bool] = None
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    regenerate_from: Optional[str] = None


def _sse(events: Iterator[dict[str, Any]]) -> Iterator[bytes]:
    for event in events:
        yield f"data: {json.dumps(event, default=str)}\n\n".encode()


@app.post("/v1/conversations/{conversation_id}/chat")
def chat(conversation_id: str, payload: ChatInput, c: AppContext = Depends(ctx)) -> StreamingResponse:
    if c.chat.is_streaming(conversation_id):
        raise HTTPException(409, "This conversation is already generating a reply.")
    events = c.chat.stream_turn(
        conversation_id, user_content=payload.content, thinking=payload.thinking,
        web_search=payload.web_search, attachments=payload.attachments,
        regenerate_from=payload.regenerate_from,
    )
    return StreamingResponse(
        _sse(events), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@app.post("/v1/conversations/{conversation_id}/stop")
def stop_chat(conversation_id: str, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return {"stopped": c.chat.stop(conversation_id)}


@app.get("/v1/search")
def search_everything(q: str = Query(min_length=1), c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return {
        "messages": c.store.search_messages(q),
        "memories": c.memory.list(query=q, limit=20),
        "documents": [d for d in c.rag.list_documents() if q.lower() in d["title"].lower()][:20],
    }


# ------------------------------------------------------------------- memories
class MemoryInput(BaseModel):
    content: str = Field(min_length=1)
    scope: str = "global"
    project_id: Optional[str] = None
    category: str = "fact"
    pinned: bool = False


class MemoryPatch(BaseModel):
    content: Optional[str] = None
    category: Optional[str] = None
    scope: Optional[str] = None
    project_id: Optional[str] = None
    pinned: Optional[bool] = None
    active: Optional[bool] = None


@app.get("/v1/memories")
def list_memories(scope: str = "all", project_id: Optional[str] = None, q: str = "",
                  include_inactive: bool = True, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return {
        "memories": c.memory.list(scope, project_id, q, include_inactive),
        "stats": c.memory.stats(),
    }


@app.post("/v1/memories", status_code=201)
def create_memory(payload: MemoryInput, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return c.memory.create(payload.content, scope=payload.scope, project_id=payload.project_id,
                           category=payload.category, source="manual", pinned=payload.pinned)


@app.patch("/v1/memories/{memory_id}")
def update_memory(memory_id: str, payload: MemoryPatch, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    updated = c.memory.update(memory_id, payload.model_dump(exclude_none=True))
    if updated is None:
        raise HTTPException(404, "Memory not found")
    return updated


@app.delete("/v1/memories/{memory_id}", status_code=204)
def delete_memory(memory_id: str, c: AppContext = Depends(ctx)) -> None:
    c.memory.delete(memory_id)


@app.post("/v1/memories/clear")
def clear_memories(scope: str = "all", project_id: Optional[str] = None,
                   c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return {"deleted": c.memory.clear(scope, project_id)}


# ------------------------------------------------------------------ documents
@app.get("/v1/documents")
def list_documents(project_id: Optional[str] = None, scope: str = "all",
                   c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return {"documents": c.rag.list_documents(project_id, scope),
            "supported": sorted(SUPPORTED_SUFFIXES)}


@app.post("/v1/documents", status_code=201)
async def upload_document(file: UploadFile = File(...), project_id: Optional[str] = Form(None),
                          c: AppContext = Depends(ctx)) -> dict[str, Any]:
    data = await file.read()
    if not data:
        raise HTTPException(400, "That file is empty.")
    return c.rag.create_document(
        project_id=project_id or None, filename=file.filename or "document",
        data=data, mime=file.content_type or "",
    )


@app.get("/v1/documents/{document_id}")
def get_document(document_id: str, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    document = c.rag.get_document(document_id)
    if document is None:
        raise HTTPException(404, "Document not found")
    document["chunks"] = c.rag.document_chunks(document_id)
    return document


@app.post("/v1/documents/{document_id}/reindex")
def reindex_document(document_id: str, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    try:
        return c.rag.index_document(document_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.delete("/v1/documents/{document_id}", status_code=204)
def delete_document(document_id: str, c: AppContext = Depends(ctx)) -> None:
    c.rag.delete_document(document_id)


@app.get("/v1/documents/{document_id}/file")
def download_document(document_id: str, c: AppContext = Depends(ctx)) -> FileResponse:
    document = c.rag.get_document(document_id)
    if document is None:
        raise HTTPException(404, "Document not found")
    path = c.settings.documents_dir / document["rel_path"]
    if not path.exists():
        raise HTTPException(404, "The original file is missing from disk.")
    return FileResponse(path, filename=document["filename"])


@app.post("/v1/rag/search")
def rag_search(q: str = Query(min_length=1), project_id: Optional[str] = None, top_k: int = 6,
               c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return {"results": c.rag.search(q, project_id, top_k)}


# ------------------------------------------------------------------- settings
@app.get("/v1/settings")
def get_all_settings(c: AppContext = Depends(ctx)) -> dict[str, Any]:
    data = c.config.all()
    data["_meta"] = {
        "data_dir": str(c.settings.data_dir),
        "schema_version": SCHEMA_VERSION,
        "backup_format_version": BACKUP_FORMAT_VERSION,
        "credentials": c.credentials.status(),
        "keychain_available": c.credentials.available(),
        "stats": c.store.stats(),
    }
    return data


@app.patch("/v1/settings/{section}")
def update_settings(section: str, patch: dict[str, Any], c: AppContext = Depends(ctx)) -> dict[str, Any]:
    if section not in c.config.all():
        raise HTTPException(404, f"Unknown settings section '{section}'.")
    if section == "privacy":
        patch.pop("telemetry", None)  # cannot be switched on; there is none
    return {section: c.config.update(section, patch)}


class CredentialInput(BaseModel):
    key: str
    value: str = ""


@app.post("/v1/credentials")
def set_credential(payload: CredentialInput, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    try:
        c.credentials.set(payload.key, payload.value)
    except Exception as exc:
        raise HTTPException(500, f"Keychain write failed: {exc}") from exc
    return {"credentials": c.credentials.status()}


@app.delete("/v1/credentials/{key}")
def delete_credential(key: str, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    c.credentials.delete(key)
    return {"credentials": c.credentials.status()}


# ----------------------------------------------------------------- web search
@app.get("/v1/tools/web-search/status")
def web_search_status(c: AppContext = Depends(ctx)) -> dict[str, Any]:
    available, reason = c.web.available()
    return {"available": available, "reason": reason, **c.web.config()}


@app.post("/v1/tools/web-search")
def run_web_search(q: str = Query(min_length=1), c: AppContext = Depends(ctx)) -> dict[str, Any]:
    try:
        return {"results": [r.to_dict() for r in c.web.search(q, fetch_pages=False)]}
    except WebSearchDisabled as exc:
        raise HTTPException(403, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc


# -------------------------------------------------------------------- backups
class BackupInput(BaseModel):
    label: str = ""


@app.get("/v1/backups")
def list_backups(c: AppContext = Depends(ctx)) -> dict[str, Any]:
    return {"backups": backup_service.list_backups(c.settings),
            "excludes": list(backup_service.EXCLUDED),
            "format_version": BACKUP_FORMAT_VERSION}


@app.post("/v1/backups/export")
def export_backup(payload: BackupInput, c: AppContext = Depends(ctx)) -> dict[str, Any]:
    path = backup_service.export_backup(c.settings, c.db, payload.label)
    return {"path": str(path), "name": path.name, "size_bytes": path.stat().st_size}


@app.get("/v1/backups/{name}/download")
def download_backup(name: str, c: AppContext = Depends(ctx)) -> FileResponse:
    path = (c.settings.backups_dir / name).resolve()
    if not path.is_file() or path.parent != c.settings.backups_dir.resolve():
        raise HTTPException(404, "Backup not found")
    return FileResponse(path, filename=path.name, media_type="application/zip")


@app.delete("/v1/backups/{name}", status_code=204)
def delete_backup(name: str, c: AppContext = Depends(ctx)) -> None:
    path = (c.settings.backups_dir / name).resolve()
    if path.is_file() and path.parent == c.settings.backups_dir.resolve():
        path.unlink()


@app.post("/v1/backups/import")
async def import_backup(file: UploadFile = File(...), c: AppContext = Depends(ctx)) -> dict[str, Any]:
    import tempfile
    data = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".aster-backup", delete=False) as handle:
        handle.write(data)
        temporary = Path(handle.name)
    try:
        result = backup_service.import_backup(c.settings, c.db, temporary)
    except backup_service.BackupError as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        temporary.unlink(missing_ok=True)
    return result


@app.post("/v1/data/reset")
def reset_data(confirm: str = Query(...), c: AppContext = Depends(ctx)) -> dict[str, Any]:
    """Delete all personal data after taking a safety backup."""
    if confirm != "DELETE":
        raise HTTPException(400, "Confirmation phrase does not match.")
    safety = backup_service.export_backup(c.settings, c.db, label="pre-reset")
    with c.db.write() as connection:
        for table in ("citations", "attachments", "chunks", "documents", "memories",
                      "messages", "conversations", "projects", "settings", "embeddings"):
            connection.execute(f"DELETE FROM {table}")
    import shutil
    if c.settings.documents_dir.exists():
        shutil.rmtree(c.settings.documents_dir)
    c.settings.ensure()
    return {"reset": True, "safety_backup": str(safety)}


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> JSONResponse:  # pragma: no cover
    logger.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": str(exc)})


# Serve the built UI when it exists, so the packaged app is a single process.
_static = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if _static.is_dir():
    app.mount("/", StaticFiles(directory=_static, html=True), name="ui")
