"""One interview = one folder in data/interviews/. The pipeline chains every step:
transcription -> analysis by Claude -> Word report, and records progress in meta.json."""
from __future__ import annotations

import json
import re
import shutil
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import paths

STEPS = ("record", "transcribe", "analyse", "report")
AUDIO_EXT = {".caf", ".wav", ".m4a", ".mp3", ".mp4", ".mov", ".aac", ".ogg", ".opus", ".webm", ".flac", ".mkv"}

Progress = Callable[[str, str], None]  # (step, message)


def _slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:40]


@dataclass
class Interview:
    folder: Path

    @property
    def id(self) -> str:
        return self.folder.name

    @property
    def meta(self) -> dict:
        f = self.folder / "meta.json"
        return json.loads(f.read_text("utf-8")) if f.exists() else {}

    def update(self, **changes) -> dict:
        meta = self.meta
        meta.update(changes)
        (self.folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")
        return meta

    @property
    def created(self) -> datetime:
        return datetime.fromisoformat(self.meta.get("created", datetime.now().isoformat()))

    @property
    def report_path(self) -> Path | None:
        name = self.meta.get("report")
        return self.folder / name if name and (self.folder / name).exists() else None

    def audio_files(self) -> list[Path]:
        return [p for p in self.folder.iterdir() if p.suffix.lower() in AUDIO_EXT]


def new_interview(context: str = "", language: str = "auto") -> Interview:
    paths.ensure_data()
    now = datetime.now()
    folder = paths.INTERVIEWS / now.strftime("%Y-%m-%d_%H-%M-%S")
    folder.mkdir(parents=True, exist_ok=False)
    iv = Interview(folder)
    iv.update(created=now.isoformat(timespec="seconds"), context=context, language=language,
              status="recording", step="record")
    return iv


def import_recording(file: Path, context: str = "", language: str = "auto") -> Interview:
    file = Path(file)
    iv = new_interview(context, language)
    shutil.copy2(file, iv.folder / f"source{file.suffix.lower()}")
    created = datetime.fromtimestamp(file.stat().st_mtime)
    iv.update(created=created.isoformat(timespec="seconds"), status="queued", step="transcribe",
              source_name=file.name)
    return iv


def list_interviews() -> list[Interview]:
    if not paths.INTERVIEWS.exists():
        return []
    return sorted((Interview(f) for f in paths.INTERVIEWS.iterdir() if (f / "meta.json").exists()),
                  key=lambda iv: iv.created, reverse=True)


def run(iv: Interview, settings: dict, progress: Progress = lambda s, m: print(m),
        from_step: str = "transcribe") -> Path:
    """Run the pipeline from `from_step` ("transcribe" or "analyse"). Returns the report path."""
    from .analyze import analyze
    from .report import build_report
    from .transcribe import transcribe, transcribe_pair, transcript_text

    meta = iv.meta
    if meta.get("mock"):  # mock interview: the transcript was written during the session
        from_step = "analyse"
    language = None if meta.get("language", "auto") == "auto" else meta["language"]
    try:
        transcript_file = iv.folder / "transcript.json"
        if from_step == "transcribe" or not transcript_file.exists():
            iv.update(status="processing", step="transcribe", error=None)
            progress("transcribe", "Transcribing the conversation...")
            sources = [p for p in iv.audio_files() if p.stem == "source"]
            if sources:
                transcript = transcribe(sources[0], language, settings["whisper_model"])
            else:
                me, them = iv.folder / "me.caf", iv.folder / "them.caf"
                transcript = transcribe_pair(me if me.exists() else None, them if them.exists() else None,
                                             language, settings["whisper_model"],
                                             progress=lambda m: progress("transcribe", m))
            transcript_file.write_text(json.dumps(transcript, ensure_ascii=False, indent=2), "utf-8")
            (iv.folder / "transcript.txt").write_text(transcript_text(transcript), "utf-8")
        transcript = json.loads(transcript_file.read_text("utf-8"))

        iv.update(status="processing", step="analyse", error=None)
        progress("analyse", "The AI is analysing your answers (1-3 min)...")
        report = analyze(transcript, meta.get("context", ""), iv.created.date())
        (iv.folder / "analysis.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")

        iv.update(step="report")
        progress("report", "Writing the report...")
        parts = [iv.created.strftime("%Y-%m-%d")] + [_slug(report[k]) for k in ("company", "job_title") if report.get(k)]
        prefix = "Entretien" if report.get("language") == "fr" else "Interview"
        name = f"{prefix}_{'_'.join(p for p in parts if p)}.docx"
        old = iv.report_path
        if old and old.name != name:
            old.unlink()
        out = build_report(report, transcript, iv.folder / name, iv.created)

        if settings.get("delete_audio"):
            for f in iv.audio_files():
                f.unlink()
        iv.update(status="done", step="done", report=name, score=report["overall_score"],
                  company=report.get("company", ""), job_title=report.get("job_title", ""),
                  questions=len(report["qa"]), language_detected=report.get("language"))
        progress("done", f"Report ready — {report['overall_score']}/10")
        return out
    except BaseException as e:  # SystemExit from helpers included
        msg = str(e) or e.__class__.__name__
        iv.update(status="error", error=msg)
        raise RuntimeError(msg) from e


def delete(iv: Interview) -> None:
    shutil.rmtree(iv.folder)
