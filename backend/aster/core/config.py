"""Application paths, versions and runtime configuration.

Aster is local-first: every path resolved here lives on this Mac, and nothing
in the data directory is transmitted anywhere unless the user explicitly turns
on an external service in Settings.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

APP_NAME = "Aster"

# Bumped whenever the SQLite schema changes; see db/migrations.py.
SCHEMA_VERSION = 1

# Bumped whenever the .aster-backup archive layout changes. Import refuses
# archives newer than this so a future format never silently corrupts data.
BACKUP_FORMAT_VERSION = 1

DEFAULT_MODEL_DIRS = (Path.home() / ".cache" / "huggingface" / "hub",)


@dataclass(frozen=True)
class Settings:
    data_dir: Path

    @property
    def database_path(self) -> Path:
        return self.data_dir / "aster.db"

    @property
    def documents_dir(self) -> Path:
        """Original uploaded files. Included in backups."""
        return self.data_dir / "documents"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def cache_dir(self) -> Path:
        """Derived data (embeddings, extracted text). Rebuildable, not backed up."""
        return self.data_dir / "cache"

    def ensure(self) -> "Settings":
        for path in (self.data_dir, self.documents_dir, self.backups_dir, self.cache_dir):
            path.mkdir(parents=True, exist_ok=True)
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    override = os.getenv("ASTER_DATA_DIR")
    data_dir = (
        Path(override).expanduser().resolve()
        if override
        else Path.home() / "Library" / "Application Support" / APP_NAME
    )
    return Settings(data_dir=data_dir).ensure()
