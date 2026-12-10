"""API keys: stored in the macOS Keychain; if macOS refuses (e.g. the app's signature changed),
in a private file readable only by you (data folder, .keys.json, permissions 600)."""
from __future__ import annotations

import json
import os

from . import paths

_SERVICE = "Interviewer"


def _file():
    return paths.DATA / ".keys.json"


def _read_file() -> dict:
    try:
        return json.loads(_file().read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write_file(data: dict) -> None:
    paths.ensure_data()
    f = _file()
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(data, out)
    os.chmod(f, 0o600)


def get(name: str) -> str | None:
    try:
        import keyring
        value = keyring.get_password(_SERVICE, name)
        if value:
            return value
    except Exception:
        pass
    return _read_file().get(name)


def set(name: str, value: str | None) -> str:
    """Saves (or removes, if value is empty) a key. Returns where it was saved."""
    data = _read_file()
    try:
        import keyring
        if value:
            keyring.set_password(_SERVICE, name, value.strip())
        else:
            try:
                keyring.delete_password(_SERVICE, name)
            except Exception:
                pass
        where = "Keychain"
        if name in data:  # an older fallback copy
            data.pop(name)
            _write_file(data)
        return where
    except Exception:
        if value:
            data[name] = value.strip()
        else:
            data.pop(name, None)
        _write_file(data)
        return "private file"
