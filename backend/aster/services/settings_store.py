from __future__ import annotations

import copy
import json
from typing import Any

from aster.core.defaults import DEFAULT_SETTINGS
from aster.core.util import utcnow
from aster.db.database import Database


def _merge(base: Any, override: Any) -> Any:
    """Deep-merge stored values over defaults so new settings keys added in a
    future version appear automatically for existing installs."""
    if isinstance(base, dict) and isinstance(override, dict):
        merged = dict(base)
        for key, value in override.items():
            merged[key] = _merge(base.get(key), value) if key in base else value
        return merged
    return override


class SettingsStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def all(self) -> dict[str, Any]:
        stored = {row["key"]: json.loads(row["value"]) for row in self.db.query("SELECT key, value FROM settings")}
        result = copy.deepcopy(DEFAULT_SETTINGS)
        for section, value in stored.items():
            result[section] = _merge(result.get(section), value)
        # Telemetry is not a user-tunable lie: Aster has no telemetry at all.
        result["privacy"]["telemetry"] = False
        return result

    def section(self, name: str) -> dict[str, Any]:
        return self.all().get(name, {})

    def update(self, name: str, patch: dict[str, Any]) -> dict[str, Any]:
        current = self.section(name)
        merged = _merge(current, patch)
        with self.db.write() as connection:
            connection.execute(
                "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (name, json.dumps(merged), utcnow()),
            )
        return self.section(name)
