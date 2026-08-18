"""Backup export/import round-trip and its safety rails."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from aster.services import backups


def _populate(context):
    project = context.store.create_project("Work", "desc", "be brief")
    conversation = context.store.create_conversation(project["id"], "Planning")
    context.store.add_message(conversation["id"], "user", "hello there")
    context.store.add_message(conversation["id"], "assistant", "hi")
    context.memory.create("Prefers dark mode", category="preference")
    context.rag.create_document(project_id=project["id"], filename="n.md", data=b"# Note\n\nRemember BLUEHERON.")
    return project, conversation


def test_export_excludes_weights_and_credentials(context):
    _populate(context)
    archive_path = backups.export_backup(context.settings, context.db)

    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
    assert "manifest.json" in names and "aster.db" in names
    assert any(name.startswith("documents/") for name in names)
    assert not any(name.endswith((".safetensors", ".npz", ".bin")) for name in names)

    manifest = backups.inspect_backup(archive_path)
    assert manifest["format_version"] == backups.BACKUP_FORMAT_VERSION
    assert manifest["counts"]["messages"] == 2
    assert "credentials (macOS Keychain)" in manifest["excludes"]


def test_round_trip_restores_everything(context):
    _populate(context)
    archive_path = backups.export_backup(context.settings, context.db)

    for table in ("messages", "conversations", "projects", "memories", "documents"):
        with context.db.write() as connection:
            connection.execute(f"DELETE FROM {table}")
    assert context.store.stats()["messages"] == 0

    backups.import_backup(context.settings, context.db, archive_path)

    stats = context.store.stats()
    assert stats["messages"] == 2
    assert stats["projects"] == 1
    assert stats["memories"] == 1
    # Documents come back indexed and still scoped to their project.
    restored_project = context.store.list_projects()[0]
    assert context.rag.search("BLUEHERON", restored_project["id"])
    # ...and the original file is on disk again, not just the row.
    document = context.rag.list_documents()[0]
    assert (context.settings.documents_dir / document["rel_path"]).exists()


def test_import_creates_a_safety_backup_first(context):
    _populate(context)
    archive_path = backups.export_backup(context.settings, context.db)
    result = backups.import_backup(context.settings, context.db, archive_path)
    assert Path(result["safety_backup"]).exists()


def test_rejects_a_non_archive(context, tmp_path):
    junk = tmp_path / "bad.aster-backup"
    junk.write_bytes(b"definitely not a zip")
    with pytest.raises(backups.BackupError):
        backups.inspect_backup(junk)


def test_rejects_a_future_format_version(context, tmp_path):
    archive_path = tmp_path / "future.aster-backup"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("manifest.json", '{"format_version": 99}')
        archive.writestr("aster.db", b"")
    with pytest.raises(backups.BackupError, match="format v99"):
        backups.inspect_backup(archive_path)


def test_rejects_path_traversal(context, tmp_path):
    archive_path = tmp_path / "evil.aster-backup"
    real = backups.export_backup(context.settings, context.db)
    with zipfile.ZipFile(real) as source, zipfile.ZipFile(archive_path, "w") as target:
        for name in source.namelist():
            target.writestr(name, source.read(name))
        target.writestr("../../escaped.txt", b"nope")
    with pytest.raises(backups.BackupError, match="unsafe path"):
        backups.import_backup(context.settings, context.db, archive_path)
