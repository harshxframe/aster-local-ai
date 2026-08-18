"""Regression tests for interrupted generations.

A reply that is cut short — the user reloads, or Aster quits — must never
leave a row stuck at status='streaming', and whatever was generated so far
must survive.
"""
from __future__ import annotations

from aster.core.config import Settings
from aster.core.context import AppContext


def test_progress_is_checkpointed_while_streaming(context):
    conversation = context.store.create_conversation(None, "Chat")
    message = context.store.add_message(conversation["id"], "assistant", "", status="streaming")

    context.store.update_progress(message["id"], "half an answ", "partial reasoning")

    stored = context.store.list_messages(conversation["id"])[0]
    assert stored["content"] == "half an answ"
    assert stored["reasoning"] == "partial reasoning"
    # Still in flight: a checkpoint must not mark it finished.
    assert stored["status"] == "streaming"


def test_conversation_reports_that_it_is_streaming(context):
    conversation = context.store.create_conversation(None, "Chat")
    context.store.add_message(conversation["id"], "assistant", "", status="streaming")
    # This is the flag the UI uses to decide whether to reconnect.
    assert any(m["status"] == "streaming" for m in context.store.list_messages(conversation["id"]))


def test_restart_closes_out_interrupted_replies(tmp_path):
    settings = Settings(data_dir=tmp_path)
    first = AppContext(settings)
    conversation = first.store.create_conversation(None, "Chat")
    first.store.add_message(conversation["id"], "user", "hello")
    first.store.add_message(conversation["id"], "assistant", "partial text", status="streaming")
    first.close()

    # Aster starts again after being killed mid-reply.
    second = AppContext(settings)
    assert second.recovered_messages == 1

    messages = second.store.list_messages(conversation["id"])
    assert messages[-1]["status"] == "stopped"
    assert messages[-1]["content"] == "partial text"   # nothing thrown away
    assert "Interrupted" in (messages[-1]["error"] or "")
    second.close()


def test_recovery_is_a_no_op_when_nothing_was_interrupted(tmp_path):
    settings = Settings(data_dir=tmp_path)
    first = AppContext(settings)
    conversation = first.store.create_conversation(None, "Chat")
    first.store.add_message(conversation["id"], "assistant", "all done")
    first.close()

    second = AppContext(settings)
    assert second.recovered_messages == 0
    assert second.store.list_messages(conversation["id"])[0]["status"] == "complete"
    second.close()


def test_end_event_is_not_emitted_from_a_finally_block():
    """Yielding in `finally` raises RuntimeError when a client disconnects,
    which used to strand messages at status='streaming'."""
    import ast
    import inspect
    import textwrap

    from aster.services.chat import ChatService

    tree = ast.parse(textwrap.dedent(inspect.getsource(ChatService.stream_turn)))
    finally_bodies = [
        node for block in ast.walk(tree) if isinstance(block, ast.Try)
        for statement in block.finalbody for node in ast.walk(statement)
    ]
    assert not [node for node in finally_bodies if isinstance(node, (ast.Yield, ast.YieldFrom))]
