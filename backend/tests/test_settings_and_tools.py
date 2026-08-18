"""Settings merge behaviour, privacy invariants and tool gating."""
from __future__ import annotations

import pytest

from aster.services.websearch import WebSearchDisabled, _clean_ddg_url


def test_defaults_are_private(context):
    settings = context.config.all()
    assert settings["privacy"]["telemetry"] is False
    assert settings["privacy"]["allow_network"] is False
    assert settings["tools"]["web_search"]["enabled"] is False


def test_telemetry_cannot_be_switched_on(context):
    context.config.update("privacy", {"telemetry": True})
    assert context.config.all()["privacy"]["telemetry"] is False


def test_updates_merge_rather_than_replace(context):
    context.config.update("generation", {"temperature": 0.2})
    generation = context.config.section("generation")
    assert generation["temperature"] == 0.2
    assert generation["max_tokens"] == 2048       # untouched key survives

    context.config.update("tools", {"web_search": {"max_results": 9}})
    web = context.config.section("tools")["web_search"]
    assert web["max_results"] == 9
    assert web["enabled"] is False                # nested sibling survives


def test_web_search_needs_both_switches(context):
    assert context.web.available() == (False, "Network access is turned off in Privacy settings.")

    context.config.update("privacy", {"allow_network": True})
    available, reason = context.web.available()
    assert not available and "Web search is turned off" in reason

    context.config.update("tools", {"web_search": {"enabled": True}})
    assert context.web.available() == (True, "")


def test_search_refuses_while_disabled(context):
    with pytest.raises(WebSearchDisabled):
        context.web.search("anything")


def test_duckduckgo_redirects_are_unwrapped():
    wrapped = "//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%3Fb%3D1&rut=x"
    assert _clean_ddg_url(wrapped) == "https://example.com/a?b=1"
    assert _clean_ddg_url("https://plain.example") == "https://plain.example"


def test_prompt_keeps_volatile_context_out_of_the_system_message(context):
    """The system prefix must stay stable so the KV cache can be reused."""
    project = context.store.create_project("Work", instructions="Be terse.")
    system = context.chat.build_system_prompt(project=project)
    assert "Be terse." in system

    block = context.chat.build_context_block(
        [{"content": "Likes tea"}],
        [{"document_title": "Doc", "content": "chunk text", "page": 2}],
        [{"title": "Page", "url": "https://e.com", "snippet": "snip"}],
    )
    assert "Likes tea" in block and "chunk text" in block and "https://e.com" in block
    # None of it leaks into the cached prefix.
    assert "Likes tea" not in system and "chunk text" not in system


def test_context_block_is_empty_without_retrieval(context):
    assert context.chat.build_context_block([], [], []) == ""
