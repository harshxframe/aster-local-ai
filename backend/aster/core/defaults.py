"""Default settings.

Privacy posture: every switch that could send data off this Mac starts OFF.
"""
from __future__ import annotations

from typing import Any

DEFAULT_SETTINGS: dict[str, Any] = {
    "profile": {
        "name": "",
        "role": "",
        "about": "",
        "goals": "",
        "preferences": "",
        "tone": "balanced",
        "response_length": "balanced",
        "custom_instructions": "",
        "enabled": True,
    },
    "generation": {
        "temperature": 0.7,
        "top_p": 0.95,
        "max_tokens": 2048,
        "context_messages": 20,
        "default_model_id": None,
        "default_thinking": False,
    },
    "memory": {
        "enabled": True,
        "auto_extract": True,
        "recall_limit": 6,
        "min_confidence": 0.35,
    },
    "rag": {
        "enabled": True,
        "top_k": 6,
        "chunk_size": 1200,
        "chunk_overlap": 180,
        "min_score": 0.0,
    },
    "tools": {
        # Explicit, per-tool permission. Nothing is implicitly granted.
        "web_search": {"enabled": False, "provider": "duckduckgo", "max_results": 5, "require_approval": False},
    },
    "privacy": {
        "telemetry": False,          # Never enabled; present so the UI can prove it.
        "allow_network": False,      # Master switch gating every outbound request.
        "redact_backups": False,
    },
    "appearance": {"theme": "system", "accent": "aster", "font_scale": 1.0, "reduce_motion": False},
}
