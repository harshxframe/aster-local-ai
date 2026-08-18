"""Chunking, ingest and project-scoped retrieval."""
from __future__ import annotations

from aster.services.rag import chunk_text

SOLAR = b"""# Efficiency

Perovskite tandem cells reached 33.9% in 2024.
Silicon plateaus near 27% because of the Shockley-Queisser limit.

# Costs

Levelised solar cost fell to $0.03 per kWh in sunny regions.
"""


def test_chunking_keeps_heading_context():
    chunks = chunk_text("# Alpha\n\nBody one.\n\n# Beta\n\nBody two.", size=400, overlap=0)
    assert any("Alpha" in c["content"] and "Body one" in c["content"] for c in chunks)
    assert any("Beta" in c["content"] and "Body two" in c["content"] for c in chunks)


def test_chunking_splits_an_oversized_paragraph():
    chunks = chunk_text("word " * 2000, size=500, overlap=50)
    assert len(chunks) > 1
    assert all(len(c["content"]) <= 1200 for c in chunks)


def test_ingest_and_retrieve(context):
    project = context.store.create_project("Solar")
    document = context.rag.create_document(
        project_id=project["id"], filename="solar.md", data=SOLAR, mime="text/markdown")

    assert document["status"] == "ready"
    assert document["chunk_count"] >= 1

    hits = context.rag.search("perovskite efficiency", project["id"])
    assert hits and "Perovskite" in hits[0]["content"]

    cost = context.rag.search("levelised cost per kWh", project["id"])
    assert cost and "0.03" in cost[0]["content"]


def test_retrieval_is_scoped_to_its_project(context):
    a = context.store.create_project("A")
    b = context.store.create_project("B")
    context.rag.create_document(project_id=a["id"], filename="solar.md", data=SOLAR)

    assert context.rag.search("perovskite", a["id"])
    assert context.rag.search("perovskite", b["id"]) == []


def test_retrieval_can_be_limited_to_the_attached_document(context):
    project = context.store.create_project("Solar")
    old = context.rag.create_document(
        project_id=project["id"], filename="old.md", data=b"The old report says blue.")
    current = context.rag.create_document(
        project_id=project["id"], filename="current.md", data=b"The current report says green.")

    hits = context.rag.search("report", project["id"], document_ids=[current["id"]])
    assert hits and all(hit["document_id"] == current["id"] for hit in hits)
    assert "green" in hits[0]["content"]
    assert old["id"] not in {hit["document_id"] for hit in hits}


def test_attached_document_fallback_handles_generic_prompts(context):
    document = context.rag.create_document(
        project_id=None, filename="current.md", data=b"Current details appear in this file.")

    # “Summarise it” has no document terms, so lexical retrieval cannot
    # find a hit. The chat uses this fallback for explicit attachments.
    assert context.rag.search("summarise it", document_ids=[document["id"]]) == []
    chunks = context.rag.chunks_for_documents([document["id"]])
    assert chunks and chunks[0]["document_id"] == document["id"]
    assert "Current details" in chunks[0]["content"]


def test_unsupported_file_fails_gracefully(context):
    document = context.rag.create_document(
        project_id=None, filename="thing.xyz", data=b"binary junk")
    assert document["status"] == "failed"
    assert "Unsupported" in document["error"]


def test_deleting_a_document_removes_its_chunks(context):
    document = context.rag.create_document(project_id=None, filename="solar.md", data=SOLAR)
    context.rag.delete_document(document["id"])
    assert context.rag.search("perovskite") == []
