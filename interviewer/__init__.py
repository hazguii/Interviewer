"""Interviewer: record, transcribe and grade job interviews."""
from __future__ import annotations

from pathlib import Path


def _version() -> str:
    # pyproject.toml is the single source of truth; read it directly so a bump is picked up
    # without reinstalling (installed metadata of an editable install does not refresh).
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    if pyproject.exists():
        import tomllib
        return tomllib.loads(pyproject.read_text())["project"]["version"]
    from importlib.metadata import version
    return version("interviewer")


__version__ = _version()
