"""Routes AI calls to the provider chosen in Settings (Claude by default, or Gemini)."""
from __future__ import annotations

from . import claude_client, paths
from .claude_client import ClaudeError as AIError  # noqa: F401  (re-exported)

PROVIDERS = {"claude": "Claude (Anthropic)", "gemini": "Gemini (Google)"}


def provider(settings: dict | None = None) -> str:
    settings = settings or paths.load_settings()
    return settings.get("ai_provider", "claude") if settings.get("ai_provider") in PROVIDERS else "claude"


def structured_call(system: str, content: list[dict], schema: dict, effort: str = "high") -> dict:
    settings = paths.load_settings()
    if provider(settings) == "gemini":
        from . import gemini_client
        return gemini_client.structured_call(system, content, schema, settings.get("gemini_model", "auto"))
    return claude_client.structured_call(system, content, schema, effort)


def check_connection() -> str:
    settings = paths.load_settings()
    if provider(settings) == "gemini":
        from . import gemini_client
        return gemini_client.check_connection(settings.get("gemini_model", "auto"))
    return claude_client.check_connection()
