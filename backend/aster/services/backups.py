"""Versioned export / import of everything personal.

An .aster-backup is a ZIP containing:
    manifest.json   format version, app version, counts, checksum
    aster.db        the SQLite database (consistent snapshot via backup API)
    documents/      original uploaded files

Deliberately excluded: model weights (huge, re-downloadable) and credentials
(they belong in the Keychain, not in a file that travels).
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from aster.core.config import BACKUP_FORMAT_VERSION, SCHEMA_VERSION, Settings
from aster.db.database import Database
from aster.db.migrations import migrate

MANIFEST_NAME = "manifest.json"
DATABASE_NAME = "aster.db"
DOCUMENTS_DIR = "documents"
EXCLUDED = ("model weights", "credentials (macOS Keychain)", "derived caches and indexes")


class BackupError(Exception):
    pass


def _snapshot_database(source: Path, target: Path) -> None:
    """Use SQLite's online backup so a WAL-mode database is copied safely."""
    source_connection = sqlite3.connect(source)
    target_connection = sqlite3.connect(target)
    try:
        source_connection.backup(target_connection)
    finally:
        target_connection.close()
        source_connection.close()


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def export_backup(settings: Settings, db: Database, label: str = "") -> Path:
    settings.backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = f"-{label}" if label else ""
    destination = settings.backups_dir / f"aster-{stamp}{suffix}.aster-backup"

    with tempfile.TemporaryDirectory() as work_string:
        work = Path(work_string)
        database_copy = work / DATABASE_NAME
        _snapshot_database(settings.database_path, database_copy)

        counts = {}
        connection = sqlite3.connect(database_copy)
        try:
            for table in ("projects", "conversations", "messages", "memories", "documents", "chunks"):
                counts[table] = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        finally:
            connection.close()

        document_files = [p for p in settings.documents_dir.rglob("*") if p.is_file()]
        manifest = {
            "format_version": BACKUP_FORMAT_VERSION,
            "schema_version": SCHEMA_VERSION,
            "app": "Aster",
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "counts": counts,
            "document_files": len(document_files),
            "database_sha256": _digest(database_copy),
            "excludes": list(EXCLUDED),
        }

        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            archive.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2))
            archive.write(database_copy, DATABASE_NAME)
            for file in document_files:
                archive.write(file, f"{DOCUMENTS_DIR}/{file.relative_to(settings.documents_dir)}")
    return destination


def inspect_backup(path: Path) -> dict[str, Any]:
    if not zipfile.is_zipfile(path):
        raise BackupError("That file is not a valid Aster backup.")
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        if MANIFEST_NAME not in names or DATABASE_NAME not in names:
            raise BackupError("Backup is missing its manifest or database.")
        try:
            manifest = json.loads(archive.read(MANIFEST_NAME))
        except json.JSONDecodeError as exc:
            raise BackupError("Backup manifest is corrupt.") from exc

    version = int(manifest.get("format_version", 0))
    if version > BACKUP_FORMAT_VERSION:
        raise BackupError(
            f"This backup uses format v{version}, but this copy of Aster understands "
            f"v{BACKUP_FORMAT_VERSION}. Update Aster and try again."
        )
    return manifest


def import_backup(settings: Settings, db: Database, path: Path, mode: str = "replace") -> dict[str, Any]:
    """Restore a backup. `mode='replace'` swaps in the archived data after
    saving the current state to a safety backup first."""
    manifest = inspect_backup(path)
    if mode != "replace":
        raise BackupError(f"Unsupported import mode '{mode}'.")

    safety = export_backup(settings, db, label="pre-import")

    with tempfile.TemporaryDirectory() as work_string:
        work = Path(work_string)
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                # Refuse absolute paths and traversal before extracting.
                if name.startswith("/") or ".." in Path(name).parts:
                    raise BackupError(f"Backup contains an unsafe path: {name}")
            archive.extractall(work)

        incoming_database = work / DATABASE_NAME
        expected = manifest.get("database_sha256")
        if expected and _digest(incoming_database) != expected:
            raise BackupError("Backup database failed its integrity check.")

        connection = sqlite3.connect(incoming_database)
        try:
            migrate(connection)
        finally:
            connection.close()

        db.close_all()
        for sidecar in ("", "-wal", "-shm"):
            stale = Path(str(settings.database_path) + sidecar)
            if stale.exists():
                stale.unlink()
        shutil.copy2(incoming_database, settings.database_path)

        if settings.documents_dir.exists():
            shutil.rmtree(settings.documents_dir)
        settings.documents_dir.mkdir(parents=True, exist_ok=True)
        incoming_documents = work / DOCUMENTS_DIR
        if incoming_documents.exists():
            shutil.copytree(incoming_documents, settings.documents_dir, dirs_exist_ok=True)

        if settings.cache_dir.exists():
            shutil.rmtree(settings.cache_dir)   # derived data is rebuilt on demand
        settings.cache_dir.mkdir(parents=True, exist_ok=True)

    migrate(db.connect())
    return {"restored_from": str(path), "safety_backup": str(safety), "manifest": manifest}


def list_backups(settings: Settings) -> list[dict[str, Any]]:
    if not settings.backups_dir.exists():
        return []
    entries = []
    for file in sorted(settings.backups_dir.glob("*.aster-backup"), reverse=True):
        stat = file.stat()
        entry = {"name": file.name, "path": str(file), "size_bytes": stat.st_size,
                 "created_at": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds")}
        try:
            entry["manifest"] = inspect_backup(file)
        except BackupError:
            entry["manifest"] = None
        entries.append(entry)
    return entries
