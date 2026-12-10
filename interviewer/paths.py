"""Where everything lives, and the user's settings.

data/                      (private, never committed)
  profile.md               your profile — updated by Claude from your CV, editable in the app
  legal_situation.md       your personal legal facts — updated by Claude from your documents
  documents/cv/            CV files you imported
  documents/legal/         titre de séjour, visa, autorisation de travail, contracts...
  interviews/<date_time>/  one folder per interview: audio, transcript, analysis, report
  settings.json
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
TEMPLATES = ROOT / "templates"
DATA = Path(os.environ.get("INTERVIEWER_DATA", ROOT / "data"))
DOCUMENTS = DATA / "documents"
INTERVIEWS = DATA / "interviews"
PROFILE = DATA / "profile.md"
LEGAL_SITUATION = DATA / "legal_situation.md"
LEGAL_RULES = CONFIG / "legal_context.md"
SETTINGS = DATA / "settings.json"

DEFAULT_SETTINGS = {
    "mic": "default",            # device UID or "default"
    "system": "tap",             # "tap" (system audio), "none" (in person) or an input device UID
    "output": "default",         # listening device UID or "default"
    "language": "auto",          # auto | fr | en
    "auto_stop": True,
    "auto_stop_minutes": 2,
    "whisper_model": "mlx-community/whisper-large-v3-turbo",
    "delete_audio": False,
    "open_report": True,
    "hide_from_screen_sharing": True,
    "ai_provider": "claude",     # claude | gemini
    "gemini_model": "auto",      # "auto" = newest stable Gemini Pro model
}


def ensure_data() -> None:
    for d in (DATA, DOCUMENTS / "cv", DOCUMENTS / "legal", INTERVIEWS):
        d.mkdir(parents=True, exist_ok=True)
    if not PROFILE.exists():
        shutil.copy(TEMPLATES / "profile.md", PROFILE)
    if not LEGAL_SITUATION.exists():
        shutil.copy(TEMPLATES / "legal_situation.md", LEGAL_SITUATION)


def load_settings() -> dict:
    ensure_data()
    settings = dict(DEFAULT_SETTINGS)
    if SETTINGS.exists():
        try:
            settings.update(json.loads(SETTINGS.read_text("utf-8")))
        except json.JSONDecodeError:
            pass
    return settings


def save_settings(settings: dict) -> None:
    ensure_data()
    SETTINGS.write_text(json.dumps(settings, indent=2, ensure_ascii=False), "utf-8")


def helper_binary() -> Path:
    """The native audio helper (built by scripts/build_app.sh)."""
    candidates = [os.environ.get("INTERVIEWER_HELPER"), ROOT / "build" / "audiotap"]
    for c in candidates:
        if c and Path(c).exists():
            return Path(c)
    raise FileNotFoundError("Audio helper not built. Run: scripts/build_app.sh")
