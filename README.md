# Aster

A personal AI workspace that runs entirely on your Mac. Local MLX inference,
local memory, local documents, local search index. No account, no cloud, no
telemetry.

![local](https://img.shields.io/badge/inference-MLX%20on%20Apple%20silicon-7c6bf5) ![privacy](https://img.shields.io/badge/network-off%20by%20default-4ade80)

---

## Quick start

```bash
./build-app.sh && open dist/Aster.app
```

That builds the UI, compiles the native shell, and produces a self-contained
`Aster.app` (~360 MB — it embeds Python and MLX, but never model weights).

For development, run the two halves separately:

```bash
./run.sh                 # engine + built UI on http://127.0.0.1:8765
npm run dev              # hot-reloading UI on http://localhost:5173
```

Tests:

```bash
.venv/bin/python -m pytest backend/tests -q
```

## Requirements

- Apple silicon Mac, macOS 12+
- At least one MLX model in `~/.cache/huggingface/hub` (or a folder you add in
  Settings → Models). Aster never downloads models for you.

Grab one with:

```bash
.venv/bin/hf download mlx-community/Qwen3-8B-4bit
```

## What it does

**Chat.** Streaming replies, Markdown and syntax-highlighted code, attachments,
stop and regenerate, per-message token metrics.

**Thinking mode.** For models whose chat template supports it (Qwen3 and
friends), reasoning is streamed into a separate collapsible panel rather than
dumped into the answer. Capability is probed from the template, so a new model
that supports it lights up automatically.

**Projects.** Real workspaces: their own chats, documents, standing
instructions, memory, and accent colour. A project's knowledge never leaks into
another one.

**Memory.** Aster extracts durable facts about you after a reply, de-duplicates
them against what it already knows, and recalls the relevant ones on later
turns. Every memory is listed, searchable, editable, pinnable and deletable.
All extraction runs on your own local model.

**Documents.** Drop in PDF, Word, Markdown, CSV, HTML, code or text. Aster
extracts, chunks (heading-aware, with overlap) and indexes them with SQLite
FTS5. Answers cite the passages they used, and Settings → Documents has a
retrieval tester that shows exactly what would be pulled in.

**Web search.** Optional and off by default. It requires *two* switches — the
privacy master toggle and the tool itself — and the UI shows when a search runs
and which sources came back.

**About Me.** Name, role, background, goals, preferences, tone, answer length
and free-form custom instructions, included with every conversation.

**Backup.** A versioned `.aster-backup` archive of everything personal, so you
can move to another Mac.

## Privacy

- Nothing leaves the machine unless you turn on `Allow network access` **and** a
  specific tool. `WebSearchService.available()` is the single gate.
- No telemetry exists in the codebase — the setting is displayed as permanently
  off because there is no code that could send anything.
- The model has no shell, no filesystem and no network access. It can only see
  files you explicitly upload.
- Credentials live in the macOS Keychain via `keyring`; they are never written
  to the database or included in a backup.
- The engine binds to `127.0.0.1` only.

## Data

Everything lives in `~/Library/Application Support/Aster` (override with
`ASTER_DATA_DIR`):

```
aster.db        SQLite (WAL) — projects, chats, messages, memories, documents, settings
documents/      the original uploaded files
backups/        .aster-backup archives
cache/          derived data, safe to delete
```

`aster.db` carries a `user_version`; migrations in `backend/aster/db/migrations.py`
run forward automatically. A database Aster does not recognise is renamed aside
rather than touched, so nothing is ever destroyed by an upgrade.

### Backups

Settings → Data & Backup. An archive contains `manifest.json`, the database and
your source documents. It deliberately **excludes**:

- model weights (large, and re-downloadable)
- Keychain credentials
- derived caches and the search index (rebuilt on demand)

Import validates the manifest version and a SHA-256 of the database, refuses
archives from a newer format, rejects path traversal, and takes a safety backup
of your current data before replacing anything.

## Architecture

```
shell/main.swift        native macOS window (WKWebView) + engine supervision
backend/aster/
  main.py               FastAPI routes, SSE streaming
  core/                 config, service container, defaults
  db/                   connection registry, versioned migrations
  services/
    models.py           discovery, MLX runtime, thinking splitter, KV cache
    chat.py             prompt assembly, tools, turn orchestration
    memory.py           extraction, consolidation, recall
    rag.py              chunking, indexing, retrieval
    extract.py          per-format text extraction
    websearch.py        the one gated network path
    backups.py          versioned export/import
frontend/src/           React + TypeScript UI
```

Three decisions worth knowing:

**No Electron, no Rust.** The shell is ~300 lines of Swift around a `WKWebView`
that supervises the Python engine — a 119 KB binary instead of a second browser.

**Retrieved context goes in the user turn, not the system prompt.** On Apple
silicon, re-processing the prompt costs far more than decoding. Keeping the
system prefix byte-identical lets Aster reuse the KV cache across turns; only
the new tokens are processed. Follow-up turns reuse most of their prompt.

**One model resident at a time.** Loading a second model releases the first
before allocating, which is what keeps a 16 GB Mac from hitting Metal OOM.

**Generations outlive the view.** Streaming state lives in a module-level
registry (`frontend/src/lib/streams.ts`), not in the chat component. Switching
to Memory or Settings mid-reply unmounts the view but not the turn, so the
answer keeps arriving and is still there when you come back. Partial output is
checkpointed to the database once a second, so an interrupted reply keeps the
text it had already produced, and Aster closes out any reply that was in flight
when it last quit.

## Performance

Speed is set by your hardware, not by Aster — measured throughput matches raw
`mlx_lm` within noise. On a 16 GB M2 Air, a 7–8B 4-bit model decodes at roughly
6–7 tokens/second. If replies feel slow:

- Turn **Thinking** off for everyday questions; it can triple the tokens generated.
- Lower Settings → Generation → conversation history, and Documents → passages
  per reply. Prompt processing dominates on this class of machine.
- Keep memory free. Swapping hurts far more than any setting here.

## Keyboard

| | |
|---|---|
| `⌘K` | Command palette and history search |
| `⌘N` | New chat |
| `⌘\` | Toggle sidebar |
| `⌘,` | Settings |
| `Enter` / `Shift+Enter` | Send / newline |
