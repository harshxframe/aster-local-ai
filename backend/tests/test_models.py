"""Model discovery, thinking-mode parsing and error translation."""
from __future__ import annotations

import json

import pytest

from aster.services.models import (
    GenerationChunk, ThinkingSplitter, _describe, _friendly_error, discover_models,
)


def split(tokens: list[str]) -> tuple[str, str]:
    splitter = ThinkingSplitter(expect_reasoning=True)
    reasoning, content = "", ""
    for chunk in [c for token in tokens for c in splitter.feed(token)] + splitter.flush():
        if chunk.kind == "reasoning":
            reasoning += chunk.text
        else:
            content += chunk.text
    return reasoning, content


@pytest.mark.parametrize("tokens,reasoning,content", [
    (["<think>", "weighing it", "</think>", "Answer"], "weighing it", "Answer"),
    # Tags arrive split across token boundaries in real streams.
    (["<th", "ink>", "deep", "</th", "ink>", "Hi"], "deep", "Hi"),
    (list("<think>x</think>y"), "x", "y"),
    (["No tags here"], "", "No tags here"),
    (["<think>never closed"], "never closed", ""),
    (["plain <thin"], "", "plain <thin"),
    (["<think>a</think>b<think>c</think>d"], "ac", "bd"),
])
def test_thinking_splitter(tokens, reasoning, content):
    assert split(tokens) == (reasoning, content)


def test_splitter_emits_content_promptly():
    """Text must not be held back waiting for a tag that will never come."""
    splitter = ThinkingSplitter(expect_reasoning=False)
    chunks = splitter.feed("Hello there, this is a long answer")
    assert any(isinstance(c, GenerationChunk) and c.kind == "content" for c in chunks)


def test_discovery_finds_the_local_models():
    models = discover_models()
    assert models, "expected models in ~/.cache/huggingface/hub"
    assert all({"id", "name", "capabilities", "size_bytes"} <= set(m) for m in models)
    # Thinking support is probed from the chat template, not guessed from the name.
    assert any(m["capabilities"]["thinking"] for m in models)


def test_describe_detects_thinking_from_the_template(tmp_path):
    (tmp_path / "config.json").write_text(json.dumps({"model_type": "qwen3", "max_position_embeddings": 4096}))
    (tmp_path / "model.safetensors").write_bytes(b"weights")
    (tmp_path / "tokenizer_config.json").write_text(json.dumps({"chat_template": "{% if enable_thinking %}<think>{% endif %}"}))

    described = _describe(tmp_path, "org/model")
    assert described["capabilities"]["thinking"] is True
    assert described["family"] == "qwen3"


def test_describe_skips_a_folder_without_weights(tmp_path):
    (tmp_path / "config.json").write_text("{}")
    assert _describe(tmp_path, None) is None


def test_out_of_memory_gets_an_actionable_message():
    message = _friendly_error(RuntimeError(
        "[METAL] Command buffer execution failed: Insufficient Memory (00000008:kIOGPUCommandBufferCallbackErrorOutOfMemory)"))
    assert "GPU memory" in message and "smaller model" in message
