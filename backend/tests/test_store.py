"""Projects, conversations, messages and search."""
from __future__ import annotations


def test_project_lifecycle(context):
    project = context.store.create_project("Thesis", "PhD work", "Be formal.")
    assert project["name"] == "Thesis"

    context.store.update_project(project["id"], {"name": "Dissertation"})
    assert context.store.get_project(project["id"])["name"] == "Dissertation"

    listed = context.store.list_projects()
    assert [p["id"] for p in listed] == [project["id"]]

    context.store.delete_project(project["id"])
    assert context.store.get_project(project["id"]) is None


def test_deleting_a_project_removes_its_conversations(context):
    project = context.store.create_project("Temp")
    conversation = context.store.create_conversation(project["id"], "Chat")
    context.store.delete_project(project["id"])
    assert context.store.get_conversation(conversation["id"]) is None


def test_messages_round_trip_with_citations(context):
    conversation = context.store.create_conversation(None, "Chat")
    context.store.add_message(conversation["id"], "user", "hello")
    reply = context.store.add_message(conversation["id"], "assistant", "", status="streaming")
    context.store.finalize_message(reply["id"], "hi there", "some reasoning", metrics={"tokens": 4})
    context.store.add_citations(reply["id"], [{"kind": "web", "title": "Ex", "url": "https://e.com"}])

    messages = context.store.list_messages(conversation["id"])
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["content"] == "hi there"
    assert messages[1]["reasoning"] == "some reasoning"
    assert messages[1]["metrics"]["tokens"] == 4
    assert messages[1]["citations"][0]["url"] == "https://e.com"


def test_regenerate_truncates_from_a_message(context):
    conversation = context.store.create_conversation(None, "Chat")
    context.store.add_message(conversation["id"], "user", "one")
    second = context.store.add_message(conversation["id"], "assistant", "two")
    context.store.add_message(conversation["id"], "user", "three")

    context.store.delete_messages_from(conversation["id"], second["id"])
    assert [m["content"] for m in context.store.list_messages(conversation["id"])] == ["one"]


def test_full_text_search_handles_punctuation(context):
    conversation = context.store.create_conversation(None, "Chat")
    context.store.add_message(conversation["id"], "user", "How do I use C++ templates, really?")

    assert context.store.search_messages("templates")
    # A raw FTS5 MATCH on this string would be a syntax error.
    assert context.store.search_messages("C++ templates, really?") is not None
    assert context.store.search_messages("!!!") == []
