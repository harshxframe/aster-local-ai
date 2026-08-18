"""Memory CRUD, scoping and recall ranking (no model required)."""
from __future__ import annotations


def test_create_search_and_delete(context):
    memory = context.memory.create("Prefers metric units", category="preference")
    assert memory["content"] == "Prefers metric units"
    assert context.memory.list(query="metric")[0]["id"] == memory["id"]

    context.memory.update(memory["id"], {"content": "Prefers imperial units"})
    assert context.memory.get(memory["id"])["content"] == "Prefers imperial units"

    context.memory.delete(memory["id"])
    assert context.memory.get(memory["id"]) is None


def test_project_memories_do_not_leak_across_projects(context):
    a = context.store.create_project("A")
    b = context.store.create_project("B")
    context.memory.create("Uses Rust here", scope="project", project_id=a["id"])

    assert len(context.memory.recall("Rust", project_id=a["id"])) == 1
    assert context.memory.recall("Rust", project_id=b["id"]) == []


def test_pinned_memories_are_always_recalled(context):
    context.memory.create("Completely unrelated pinned note", pinned=True)
    recalled = context.memory.recall("something totally different")
    assert [m["content"] for m in recalled] == ["Completely unrelated pinned note"]


def test_recall_respects_the_disabled_switch(context):
    context.memory.create("Some fact about databases")
    context.config.update("memory", {"enabled": False})
    assert context.memory.recall("databases") == []


def test_inactive_memories_are_not_recalled(context):
    memory = context.memory.create("Dormant fact about sailing")
    context.memory.update(memory["id"], {"active": False})
    assert context.memory.recall("sailing") == []


def test_recall_increments_usage(context):
    memory = context.memory.create("Lives in Boston")
    context.memory.recall("Boston")
    assert context.memory.get(memory["id"])["use_count"] == 1
