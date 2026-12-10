"""Google Gemini as an alternative to Claude.

Takes the same inputs as `claude_client.structured_call` (Claude-style content blocks: text, image,
PDF document), so the rest of the app does not care which provider answers.
Credentials: a key saved from the app (macOS Keychain), else GEMINI_API_KEY / GOOGLE_API_KEY.
"""
from __future__ import annotations

import base64
import json
import re

from .claude_client import ClaudeError as AIError

_KEYCHAIN_SERVICE = "Interviewer"
_KEYCHAIN_ACCOUNT = "gemini_api_key"
FALLBACK_MODEL = "gemini-2.5-pro"
_resolved: dict[str, str] = {}


def get_saved_key() -> str | None:
    from . import keystore
    return keystore.get(_KEYCHAIN_ACCOUNT)


def save_key(key: str | None) -> str:
    from . import keystore
    return keystore.set(_KEYCHAIN_ACCOUNT, key)


def client():
    from google import genai
    key = get_saved_key()
    try:
        return genai.Client(api_key=key) if key else genai.Client()
    except Exception as e:  # no key anywhere
        raise AIError("No Gemini API key. Add one in Settings.") from e


def _version_key(name: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", name.split("gemini-", 1)[-1])[:3])


def available_models(c=None) -> list[str]:
    """Gemini models of this key that can generate text, newest first."""
    c = c or client()
    names = []
    for m in c.models.list():
        name = (m.name or "").removeprefix("models/")
        actions = m.supported_actions or []
        if not name.startswith("gemini-") or "generateContent" not in actions:
            continue
        if re.search(r"tts|image|audio|live|embedding|robotics|computer-use", name):
            continue
        names.append(name)
    return sorted(set(names), key=_version_key, reverse=True)


def pick_model(setting: str, c=None) -> str:
    """'auto' = the newest stable 'pro' model the key can use."""
    if setting and setting != "auto":
        return setting
    if "auto" not in _resolved:
        try:
            models = available_models(c)
        except Exception:
            models = []
        stable_pro = [m for m in models if "pro" in m and not re.search(r"preview|exp|latest", m)]
        any_pro = [m for m in models if "pro" in m]
        _resolved["auto"] = (stable_pro or any_pro or [FALLBACK_MODEL])[0]
    return _resolved["auto"]


def _error(e: Exception) -> AIError:
    from google.genai import errors
    if isinstance(e, errors.APIError):
        code, msg = getattr(e, "code", None), getattr(e, "message", "") or str(e)
        if code in (401, 403) or "API key not valid" in msg or "API_KEY_INVALID" in msg:
            return AIError("The Gemini API key was refused. Check it in Settings.")
        if code == 429:
            return AIError("Gemini rate limit or free quota reached. Try again later.")
        if code == 404:
            return AIError(f"Gemini model not found ({msg}). Pick another model in Settings.")
        return AIError(f"Gemini API error ({code}): {msg}")
    if "api_key" in str(e).lower() or "api key" in str(e).lower():
        return AIError("No Gemini API key. Add one in Settings.")
    import httpx
    if isinstance(e, httpx.HTTPError):
        return AIError("Cannot reach the Gemini API. Check your internet connection.")
    return AIError(f"Gemini error: {e}")


def check_connection(model_setting: str = "auto") -> str:
    try:
        c = client()
        model = pick_model(model_setting, c)
        c.models.get(model=model)
        return f"Connected to Gemini ({model})."
    except AIError:
        raise
    except Exception as e:
        raise _error(e) from e


def _to_parts(content: list[dict]):
    from google.genai import types
    parts = []
    for block in content:
        kind = block.get("type")
        if kind == "text":
            parts.append(types.Part.from_text(text=block["text"]))
        elif kind in ("image", "document"):
            src = block["source"]
            parts.append(types.Part.from_bytes(data=base64.standard_b64decode(src["data"]),
                                               mime_type=src["media_type"]))
        else:
            raise AIError(f"Unsupported content for Gemini: {kind}")
    return parts


def _strip_unsupported(schema):
    """Gemini's JSON-schema support is a subset: drop keywords it may reject."""
    if isinstance(schema, dict):
        return {k: _strip_unsupported(v) for k, v in schema.items() if k not in ("additionalProperties", "$schema")}
    if isinstance(schema, list):
        return [_strip_unsupported(v) for v in schema]
    return schema


def structured_call(system: str, content: list[dict], schema: dict, model_setting: str = "auto") -> dict:
    from google.genai import types
    try:
        c = client()
        model = pick_model(model_setting, c)
        response = c.models.generate_content(
            model=model,
            contents=[types.Content(role="user", parts=_to_parts(content))],
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_json_schema=_strip_unsupported(schema),
                max_output_tokens=65536,
            ),
        )
    except AIError:
        raise
    except Exception as e:
        raise _error(e) from e

    feedback = response.prompt_feedback
    if feedback and feedback.block_reason:
        raise AIError(f"Gemini blocked the request ({feedback.block_reason}).")
    candidate = (response.candidates or [None])[0]
    reason = str(getattr(candidate, "finish_reason", "") or "")
    if "MAX_TOKENS" in reason:
        raise AIError("Gemini's answer was cut off (input too long).")
    text = response.text
    if not text:
        raise AIError(f"Gemini returned no answer ({reason or 'unknown reason'}).")
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise AIError("Gemini returned an answer that is not valid JSON. Try again.") from e
