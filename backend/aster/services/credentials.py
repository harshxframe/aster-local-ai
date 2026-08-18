"""Secrets live in the macOS Keychain, never in the database or backups."""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

SERVICE = "com.aster.localai"
KNOWN_KEYS = ("search_api_key", "openai_api_key", "anthropic_api_key")


class CredentialStore:
    """Thin wrapper over `keyring`. Values are never returned to the UI --
    only whether a credential exists."""

    def __init__(self, service: str = SERVICE) -> None:
        self.service = service

    def _keyring(self) -> Any:
        import keyring
        return keyring

    def available(self) -> bool:
        try:
            self._keyring().get_keyring()
            return True
        except Exception:  # pragma: no cover
            return False

    def set(self, key: str, value: str) -> None:
        if not value:
            self.delete(key)
            return
        self._keyring().set_password(self.service, key, value)

    def get(self, key: str) -> str | None:
        try:
            return self._keyring().get_password(self.service, key)
        except Exception as exc:  # pragma: no cover
            logger.warning("Keychain read failed for %s: %s", key, exc)
            return None

    def delete(self, key: str) -> None:
        try:
            self._keyring().delete_password(self.service, key)
        except Exception:
            pass  # deleting something absent is not an error

    def status(self) -> dict[str, bool]:
        return {key: bool(self.get(key)) for key in KNOWN_KEYS}
