"""Claude API client and credential handling.

Credentials, in order: an API key saved from the app (macOS Keychain), then whatever the SDK
finds by itself (ANTHROPIC_API_KEY, or an `ant auth login` profile).
"""
from __future__ import annotations

import base64
import subprocess
import tempfile
from pathlib import Path

import anthropic

MODEL = "claude-opus-5-5"
_KEYCHAIN_SERVICE = "Interviewer"
_KEYCHAIN_ACCOUNT = "anthropic_api_key"


class ClaudeError(Exception):
    """A user-facing error message."""


def get_saved_key() -> str | None:
    try:
        import keyring
        return keyring.get_password(_KEYCHAIN_SERVICE, _KEYCHAIN_ACCOUNT)
    except Exception:
        return None


def save_key(key: str | None) -> None:
    import keyring
    if key:
        keyring.set_password(_KEYCHAIN_SERVICE, _KEYCHAIN_ACCOUNT, key.strip())
    else:
        try:
            keyring.delete_password(_KEYCHAIN_SERVICE, _KEYCHAIN_ACCOUNT)
        except Exception:
            pass


def client() -> anthropic.Anthropic:
    key = get_saved_key()
    try:
        return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    except Exception as e:  # no credential at all
        raise ClaudeError("No Claude API key. Add one in Settings.") from e


def check_connection() -> str:
    """Returns a short status string, raises ClaudeError on failure."""
    try:
        client().models.retrieve(MODEL)
        return "Connected to the Claude API."
    except ClaudeError:
        raise
    except TypeError as e:
        raise ClaudeError("No Claude API key. Add one in Settings.") from e
    except anthropic.AuthenticationError as e:
        raise ClaudeError("The API key was refused. Check it in Settings.") from e
    except anthropic.APIConnectionError as e:
        raise ClaudeError("Cannot reach the Claude API (internet connection?).") from e
    except anthropic.APIStatusError as e:
        raise ClaudeError(f"Claude API error ({e.status_code}): {e.message}") from e


def structured_call(system: str, content: list[dict], schema: dict, effort: str = "high") -> dict:
    """One Claude call that returns JSON matching `schema`."""
    import json

    try:
        with client().beta.messages.stream(
            model=MODEL,
            max_tokens=64000,
            thinking={"type": "adaptive"},
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            # If Claude Opus 5.5 declines, the API retries on a fallback model automatically.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=system,
            messages=[{"role": "user", "content": content}],
        ) as stream:
            message = stream.get_final_message()
    except ClaudeError:
        raise
    except TypeError as e:
        if "authentication" in str(e):
            raise ClaudeError("No Claude API key. Add one in Settings.") from e
        raise
    except anthropic.AuthenticationError as e:
        raise ClaudeError("The Claude API key was refused. Check it in Settings.") from e
    except anthropic.RateLimitError as e:
        raise ClaudeError("Claude API rate limit reached. Try again in a minute.") from e
    except anthropic.BadRequestError as e:
        raise ClaudeError(f"Claude API rejected the request: {e.message}") from e
    except anthropic.APIStatusError as e:
        raise ClaudeError(f"Claude API error ({e.status_code}): {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise ClaudeError("Cannot reach the Claude API. Check your internet connection.") from e

    if message.stop_reason == "refusal":
        raise ClaudeError("Claude declined this request.")
    if message.stop_reason == "max_tokens":
        raise ClaudeError("Claude's answer was cut off (input too long).")
    text = next(b.text for b in message.content if b.type == "text")
    return json.loads(text)


# --- turning files into message content -----------------------------------------------------

IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
               ".webp": "image/webp"}
CONVERT_TO_JPEG = {".heic", ".heif", ".tif", ".tiff", ".bmp"}
SUPPORTED = set(IMAGE_TYPES) | CONVERT_TO_JPEG | {".pdf", ".docx", ".txt", ".md"}


def _b64(data: bytes) -> str:
    return base64.standard_b64encode(data).decode()


def _image_bytes(path: Path) -> tuple[bytes, str]:
    """Image as JPEG/PNG no larger than 2000 px (macOS `sips`), so it fits the API limits."""
    ext = path.suffix.lower()
    if ext in IMAGE_TYPES and path.stat().st_size < 3_500_000:
        return path.read_bytes(), IMAGE_TYPES[ext]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "img.jpg"
        subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "85", "-Z", "2000",
                        str(path), "--out", str(out)], capture_output=True, check=True)
        return out.read_bytes(), "image/jpeg"


def file_to_blocks(path: Path) -> list[dict]:
    path = Path(path)
    ext = path.suffix.lower()
    label = {"type": "text", "text": f"File: {path.name}"}
    if ext == ".pdf":
        return [label, {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                       "data": _b64(path.read_bytes())}}]
    if ext in IMAGE_TYPES or ext in CONVERT_TO_JPEG:
        data, media = _image_bytes(path)
        return [label, {"type": "image", "source": {"type": "base64", "media_type": media, "data": _b64(data)}}]
    if ext == ".docx":
        from docx import Document
        doc = Document(path)
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return [{"type": "text", "text": f"<file name=\"{path.name}\">\n" + "\n".join(parts) + "\n</file>"}]
    if ext in (".txt", ".md"):
        return [{"type": "text", "text": f"<file name=\"{path.name}\">\n{path.read_text('utf-8', 'ignore')}\n</file>"}]
    raise ClaudeError(f"Unsupported file type: {path.name}")
