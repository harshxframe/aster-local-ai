"""Service container wired once at startup."""
from __future__ import annotations

from aster.core.config import Settings, get_settings
from aster.db.database import Database
from aster.db.migrations import ensure_compatible, migrate
from aster.services.chat import ChatService
from aster.services.credentials import CredentialStore
from aster.services.memory import MemoryService
from aster.services.models import MLXRuntime
from aster.services.rag import RagService
from aster.services.settings_store import SettingsStore
from aster.services.store import Store
from aster.services.websearch import WebSearchService


class AppContext:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure()
        self.archived_legacy_db = ensure_compatible(self.settings.database_path)
        self.db = Database(self.settings.database_path)
        migrate(self.db.connect())
        self.recovered_messages = self._recover_interrupted()

        self.config = SettingsStore(self.db)
        self.store = Store(self.db)
        self.runtime = MLXRuntime()
        self.rag = RagService(self.db, self.config, self.settings.documents_dir)
        self.memory = MemoryService(self.db, self.config, self.runtime)
        self.web = WebSearchService(self.config)
        self.credentials = CredentialStore()
        self.chat = ChatService(self.store, self.runtime, self.memory, self.rag, self.web, self.config)

    def _recover_interrupted(self) -> int:
        """Close out replies that were mid-flight when Aster last quit.

        Without this a crash leaves rows at status='streaming', which the UI
        would render as a reply that never finishes.
        """
        with self.db.write() as connection:
            cursor = connection.execute(
                "UPDATE messages SET status = 'stopped', "
                "error = COALESCE(error, 'Interrupted when Aster quit') "
                "WHERE status = 'streaming'"
            )
            return cursor.rowcount

    def autoload_default_model(self) -> None:
        """Restore the last-used model at startup, if it still exists."""
        from aster.services.models import discover_models

        model_id = self.config.section("generation").get("default_model_id")
        if not model_id:
            return
        info = next((m for m in discover_models(self.db) if m["id"] == model_id), None)
        if info:
            try:
                self.runtime.load(model_id, info)
            except Exception:
                pass

    def close(self) -> None:
        self.db.close_all()
