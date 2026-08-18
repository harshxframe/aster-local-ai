"""Local MLX model discovery and streaming inference.

MLX is imported lazily -- Aster starts instantly and only touches Metal once
the user actually selects a model.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

from aster.core.config import DEFAULT_MODEL_DIRS
from aster.db.database import Database

logger = logging.getLogger(__name__)

_WEIGHT_SUFFIXES = (".safetensors", ".npz")


def _humanize(repo_name: str) -> str:
    return repo_name.replace("models--", "").replace("--", "/")


def _snapshot_dirs(root: Path) -> Iterator[tuple[Path, str | None]]:
    """Yield (model_dir, repo_id) for every model under a search root.

    Handles both the HuggingFace cache layout (models--org--name/snapshots/<sha>)
    and plain directories that directly contain a config.json.
    """
    if not root.exists():
        return
    if (root / "config.json").exists():
        yield root, None
        return
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name.startswith("models--"):
            snapshots = entry / "snapshots"
            if not snapshots.is_dir():
                continue
            candidates = [s for s in snapshots.iterdir() if s.is_dir() and (s / "config.json").exists()]
            if candidates:
                newest = max(candidates, key=lambda p: p.stat().st_mtime)
                yield newest, _humanize(entry.name)
        elif (entry / "config.json").exists():
            yield entry, entry.name


def _describe(model_dir: Path, repo_id: str | None) -> dict[str, Any] | None:
    try:
        config = json.loads((model_dir / "config.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None

    weights = [p for p in model_dir.iterdir() if p.suffix in _WEIGHT_SUFFIXES]
    if not weights:
        return None

    chat_template = ""
    try:
        tokenizer_config = json.loads((model_dir / "tokenizer_config.json").read_text())
        chat_template = tokenizer_config.get("chat_template") or ""
        if isinstance(chat_template, list):  # some repos ship a list of named templates
            chat_template = json.dumps(chat_template)
    except (OSError, json.JSONDecodeError):
        tokenizer_config = {}

    quantization = config.get("quantization") or {}
    name = repo_id or config.get("_name_or_path") or model_dir.name
    try:
        size_bytes = sum(p.stat().st_size for p in weights)
    except OSError:
        size_bytes = 0

    return {
        "id": str(model_dir.resolve()),
        "name": name,
        "short_name": name.split("/")[-1],
        "path": str(model_dir.resolve()),
        "family": config.get("model_type", "unknown"),
        "size_bytes": size_bytes,
        "context_length": config.get("max_position_embeddings"),
        "quantization": (f"{quantization.get('bits')}-bit" if quantization.get("bits") else None),
        "capabilities": {
            # Probed from the actual chat template rather than guessed by name.
            "thinking": "enable_thinking" in chat_template,
            "chat": bool(chat_template),
        },
    }


def discover_models(db: Database | None = None) -> list[dict[str, Any]]:
    roots: list[Path] = []
    if db is not None:
        roots += [Path(row["path"]).expanduser() for row in db.query("SELECT path FROM model_directories WHERE enabled = 1")]
    roots += list(DEFAULT_MODEL_DIRS)

    found: dict[str, dict[str, Any]] = {}
    for root in roots:
        try:
            for model_dir, repo_id in _snapshot_dirs(root):
                described = _describe(model_dir, repo_id)
                if described and described["id"] not in found:
                    found[described["id"]] = described
        except OSError as exc:
            logger.warning("Cannot scan model directory %s: %s", root, exc)
    return sorted(found.values(), key=lambda m: m["name"].lower())


def _friendly_error(exc: Exception) -> str:
    """Turn low-level Metal/loader failures into something actionable."""
    text = str(exc)
    lowered = text.lower()
    if "insufficient memory" in lowered or "out of memory" in lowered or "outofmemory" in lowered:
        return (
            "Ran out of GPU memory. Close some apps, or pick a smaller model. "
            "Aster frees the previous model before loading a new one, but a "
            "large model still needs several gigabytes free."
        )
    if "no such file" in lowered or "not exist" in lowered:
        return "That model folder is missing. It may have been moved or deleted."
    if "safetensors" in lowered and "header" in lowered:
        return "The model files look corrupt or incomplete. Try downloading the model again."
    return text


@dataclass
class GenerationChunk:
    kind: str          # 'reasoning' | 'content'
    text: str


@dataclass
class LoadState:
    model_id: str | None = None
    info: dict[str, Any] | None = None
    loading: bool = False
    error: str | None = None
    loaded_at: float | None = None
    _lock: threading.RLock = field(default_factory=threading.RLock)


class ThinkingSplitter:
    """Splits a Qwen-style stream into reasoning and answer channels.

    The model emits `<think> ... </think>` before the answer. We buffer just
    enough to recognise a tag split across token boundaries.
    """

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self, expect_reasoning: bool) -> None:
        self.in_reasoning = False
        self.saw_open = False
        self.expect_reasoning = expect_reasoning
        self._buffer = ""

    def feed(self, text: str) -> list[GenerationChunk]:
        self._buffer += text
        out: list[GenerationChunk] = []
        while self._buffer:
            if not self.in_reasoning:
                index = self._buffer.find(self.OPEN)
                if index != -1:
                    if index:
                        out.append(GenerationChunk("content", self._buffer[:index]))
                    self._buffer = self._buffer[index + len(self.OPEN):]
                    self.in_reasoning = self.saw_open = True
                    continue
                keep = self._partial_tag_len(self.OPEN)
                if len(self._buffer) > keep:
                    out.append(GenerationChunk("content", self._buffer[: len(self._buffer) - keep]))
                    self._buffer = self._buffer[len(self._buffer) - keep:]
                break
            index = self._buffer.find(self.CLOSE)
            if index != -1:
                if index:
                    out.append(GenerationChunk("reasoning", self._buffer[:index]))
                self._buffer = self._buffer[index + len(self.CLOSE):]
                self.in_reasoning = False
                continue
            keep = self._partial_tag_len(self.CLOSE)
            if len(self._buffer) > keep:
                out.append(GenerationChunk("reasoning", self._buffer[: len(self._buffer) - keep]))
                self._buffer = self._buffer[len(self._buffer) - keep:]
            break
        return out

    def _partial_tag_len(self, tag: str) -> int:
        """Length of the trailing buffer that could still become `tag`."""
        for size in range(min(len(tag) - 1, len(self._buffer)), 0, -1):
            if tag.startswith(self._buffer[-size:]):
                return size
        return 0

    def flush(self) -> list[GenerationChunk]:
        if not self._buffer:
            return []
        kind = "reasoning" if self.in_reasoning else "content"
        out = [GenerationChunk(kind, self._buffer)]
        self._buffer = ""
        return out


class MLXRuntime:
    """Owns the single resident model. Generation is serialized: one Mac, one GPU."""

    def __init__(self) -> None:
        self.state = LoadState()
        self._model: Any = None
        self._tokenizer: Any = None
        self._generation_lock = threading.Lock()
        # One reusable KV cache, for the conversation the user is actively in.
        # Re-processing a long prompt costs far more than decoding on this
        # hardware, so reusing the prefix is the single biggest speed win.
        self._cache: Any = None
        self._cache_key: tuple[str, str] | None = None
        self._cache_tokens: list[int] = []

    # ------------------------------------------------------------------ load
    @property
    def loaded_model_id(self) -> str | None:
        return self.state.model_id

    def status(self) -> dict[str, Any]:
        return {
            "model_id": self.state.model_id,
            "info": self.state.info,
            "loading": self.state.loading,
            "error": self.state.error,
            "loaded_at": self.state.loaded_at,
        }

    def load(self, model_id: str, info: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.state._lock:
            if self.state.model_id == model_id and self._model is not None:
                return self.status()
            self.state.loading, self.state.error = True, None
        try:
            from mlx_lm import load as mlx_load

            path = Path(model_id)
            if not path.exists():
                raise FileNotFoundError(f"Model path no longer exists: {model_id}")
            # Release the previous model first. On a unified-memory Mac, holding
            # two multi-gigabyte models at once is what triggers Metal OOM.
            if self._model is not None:
                self._release()
            started = time.time()
            model, tokenizer = mlx_load(model_id)
            with self.state._lock:
                self._model, self._tokenizer = model, tokenizer
                self.state.model_id = model_id
                self.state.info = info
                self.state.loaded_at = time.time()
                self.state.loading = False
            logger.info("Loaded %s in %.1fs", model_id, time.time() - started)
        except Exception as exc:
            message = _friendly_error(exc)
            with self.state._lock:
                self.state.loading = False
                self.state.error = message
                self._release()
                self.state.model_id = None
            raise RuntimeError(message) from exc
        return self.status()

    def reset_cache(self) -> None:
        self._cache = None
        self._cache_key = None
        self._cache_tokens = []

    def _release(self) -> None:
        """Drop the resident weights and hand memory back to Metal."""
        self._model = self._tokenizer = None
        self.reset_cache()
        try:
            import gc

            import mlx.core as mx
            gc.collect()
            mx.clear_cache()
        except Exception:  # pragma: no cover - best effort memory release
            pass

    def unload(self) -> dict[str, Any]:
        with self.state._lock:
            self._release()
            self.state.model_id = None
            self.state.info = None
            self.state.loaded_at = None
        return self.status()

    def memory(self) -> dict[str, float]:
        try:
            import mlx.core as mx
            return {
                "active_gb": round(mx.get_active_memory() / 1e9, 2),
                "cache_gb": round(mx.get_cache_memory() / 1e9, 2),
                "peak_gb": round(mx.get_peak_memory() / 1e9, 2),
            }
        except Exception:
            return {}

    def supports_thinking(self) -> bool:
        template = getattr(self._tokenizer, "chat_template", "") or ""
        return "enable_thinking" in str(template)

    # ------------------------------------------------------------------ chat
    def build_prompt(self, messages: list[dict[str, str]], thinking: bool) -> str:
        if self._tokenizer is None:
            raise RuntimeError("No model is loaded.")
        kwargs: dict[str, Any] = {"tokenize": False, "add_generation_prompt": True}
        if self.supports_thinking():
            kwargs["enable_thinking"] = bool(thinking)
        try:
            return self._tokenizer.apply_chat_template(messages, **kwargs)
        except Exception:
            # Templates occasionally reject system roles or extra kwargs; fall
            # back to a plain transcript rather than failing the whole turn.
            kwargs.pop("enable_thinking", None)
            try:
                return self._tokenizer.apply_chat_template(messages, **kwargs)
            except Exception:
                lines = [f"{m['role'].upper()}: {m['content']}" for m in messages]
                return "\n\n".join(lines) + "\n\nASSISTANT:"

    def count_tokens(self, text: str) -> int:
        try:
            return len(self._tokenizer.encode(text))
        except Exception:
            return max(1, len(text) // 4)

    # ------------------------------------------------------------ kv cache
    @staticmethod
    def _shared_prefix(a: list[int], b: list[int]) -> int:
        limit = min(len(a), len(b))
        index = 0
        while index < limit and a[index] == b[index]:
            index += 1
        return index

    def _prepare_cache(self, cache_key: str | None, full_tokens: list[int]) -> tuple[list[int], Any, bool]:
        """Return (tokens_to_feed, cache, reused).

        Reuses the stored KV cache when this prompt continues where the last
        one left off, trimming back if the tail diverged (an edit or a
        regenerate). Falls back to a fresh cache otherwise.
        """
        from mlx_lm.models.cache import can_trim_prompt_cache, make_prompt_cache, trim_prompt_cache

        identity = (cache_key or "", self.state.model_id or "")
        if cache_key and self._cache is not None and self._cache_key == identity:
            shared = self._shared_prefix(self._cache_tokens, full_tokens)
            # Always leave at least one token to feed: the model needs input.
            if shared >= len(full_tokens):
                shared = len(full_tokens) - 1
            extra = len(self._cache_tokens) - shared
            if shared > 0 and (extra == 0 or can_trim_prompt_cache(self._cache)):
                if extra > 0:
                    trim_prompt_cache(self._cache, extra)
                return full_tokens[shared:], self._cache, True

        return full_tokens, make_prompt_cache(self._model), False

    def _remember_cache(self, cache_key: str | None, cache: Any, tokens: list[int]) -> None:
        # Helper generations (titles, memory extraction) pass no key; they use a
        # throwaway cache and must not disturb the conversation's own.
        if not cache_key:
            return
        self._cache = cache
        self._cache_key = (cache_key, self.state.model_id or "")
        self._cache_tokens = tokens

    def stream(
        self,
        messages: list[dict[str, str]],
        *,
        thinking: bool = False,
        temperature: float = 0.7,
        top_p: float = 0.95,
        max_tokens: int = 2048,
        should_stop: Callable[[], bool] | None = None,
        cache_key: str | None = None,
    ) -> Iterator[GenerationChunk | dict[str, Any]]:
        """Yield GenerationChunk objects, then a final dict of metrics."""
        if self._model is None or self._tokenizer is None:
            raise RuntimeError("No model is loaded. Select a model first.")

        from mlx_lm import stream_generate
        from mlx_lm.sample_utils import make_sampler

        prompt = self.build_prompt(messages, thinking)
        sampler = make_sampler(temp=float(temperature), top_p=float(top_p))
        splitter = ThinkingSplitter(expect_reasoning=thinking and self.supports_thinking())

        started = time.time()
        tokens = 0
        first_token_at: float | None = None
        stopped = False

        with self._generation_lock:
            full_tokens = self._tokenizer.encode(prompt)
            feed, cache, reused = self._prepare_cache(cache_key, full_tokens)
            prompt_tokens = len(full_tokens)
            cached_tokens = prompt_tokens - len(feed)
            produced: list[int] = []

            try:
                for response in stream_generate(
                    self._model, self._tokenizer, prompt=feed,
                    max_tokens=int(max_tokens), sampler=sampler, prompt_cache=cache,
                ):
                    token = getattr(response, "token", None)
                    if token is not None:
                        produced.append(int(token))
                    if should_stop is not None and should_stop():
                        stopped = True
                        break
                    if first_token_at is None:
                        first_token_at = time.time()
                    tokens += 1
                    text = getattr(response, "text", "") or ""
                    if text:
                        yield from splitter.feed(text)
                yield from splitter.flush()
            except Exception:
                self.reset_cache()   # cache state is no longer trustworthy
                raise
            else:
                self._remember_cache(cache_key, cache, full_tokens + produced)

        try:
            import mlx.core as mx
            mx.clear_cache()   # return this turn's KV-cache buffers to the system
        except Exception:
            pass

        now = time.time()
        elapsed = max(now - started, 1e-6)
        # Decode speed excludes prompt evaluation, which otherwise makes short
        # replies after a long prompt look artificially slow.
        decode_elapsed = max(now - first_token_at, 1e-6) if first_token_at else elapsed
        yield {
            "kind": "metrics",
            "tokens": tokens,
            "prompt_tokens": prompt_tokens,
            "cached_prompt_tokens": cached_tokens,
            "cache_reused": reused,
            "tokens_per_second": round(max(tokens - 1, 0) / decode_elapsed, 1) if tokens > 1 else 0.0,
            "elapsed_seconds": round(elapsed, 2),
            "time_to_first_token": round((first_token_at - started), 2) if first_token_at else None,
            "stopped": stopped,
            "thinking_used": splitter.saw_open,
        }
