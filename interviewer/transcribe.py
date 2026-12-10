"""Speech-to-text with Whisper running locally on Apple Silicon (mlx-whisper).

The audio never leaves your Mac at this step. Output is a list of "turns":
    {"speaker": "me" | "them" | "unknown", "start": sec, "end": sec, "text": str}
"""
from __future__ import annotations

import difflib
import json
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

DEFAULT_MODEL = "mlx-community/whisper-large-v3-turbo"

# Phrases Whisper is known to invent on silence (mostly from subtitle training data).
_HALLUCINATIONS = re.compile(
    r"(sous-titr|merci d'avoir regard|abonnez-vous|amara\.org|thank you for watching|"
    r"thanks for watching|please subscribe|n'oubliez pas de vous abonner)",
    re.IGNORECASE,
)


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True)


def _channels(path: Path) -> int:
    probe = shutil.which("ffprobe") or "ffprobe"
    out = _run([probe, "-v", "error", "-select_streams", "a:0", "-show_entries",
                "stream=channels", "-of", "json", str(path)]).stdout
    try:
        return int(json.loads(out)["streams"][0]["channels"])
    except (KeyError, IndexError, ValueError):
        return 1


def _channels_are_distinct(path: Path) -> bool:
    """True when left and right carry different audio (our dual recordings).
    A normal stereo file (e.g. a Zoom/Teams export) has near-identical channels."""
    res = _run(["ffmpeg", "-hide_banner", "-i", str(path), "-t", "600",
                "-af", "pan=mono|c0=c0-c1,volumedetect", "-f", "null", "-"])
    m = re.search(r"max_volume: (-?[\d.]+|-inf) dB", res.stderr)
    if not m or m.group(1) == "-inf":
        return False
    return float(m.group(1)) > -40.0


def _extract(path: Path, dest: Path, pan: str | None) -> Path:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path)]
    if pan:
        cmd += ["-af", pan]
    cmd += ["-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dest)]
    res = _run(cmd)
    if res.returncode != 0:
        raise SystemExit(f"ffmpeg could not read {path}:\n{res.stderr}")
    return dest


_whisper_lock = threading.Lock()  # one transcription at a time (mock interview + queue)


def _whisper(path: Path, language: str | None, model: str) -> dict:
    import mlx_whisper  # imported lazily: slow to load

    with _whisper_lock:
        return mlx_whisper.transcribe(
        str(path),
            path_or_hf_repo=model,
            language=language,
            condition_on_previous_text=False,  # reduces runaway repetitions
            word_timestamps=True,
            hallucination_silence_threshold=2.0,
        )


def _clean_segments(result: dict, speaker: str) -> list[dict]:
    segs = []
    for s in result.get("segments", []):
        text = s.get("text", "").strip()
        if not text:
            continue
        if s.get("no_speech_prob", 0) > 0.6 and s.get("avg_logprob", 0) < -1.0:
            continue
        if s.get("compression_ratio", 0) > 2.4:
            continue
        if _HALLUCINATIONS.search(text):
            continue
        segs.append({"speaker": speaker, "start": float(s["start"]), "end": float(s["end"]), "text": text})
    return segs


def _merge_turns(segments: list[dict], max_gap: float = 2.5) -> list[dict]:
    segments = sorted(segments, key=lambda s: s["start"])
    turns: list[dict] = []
    for s in segments:
        if turns and turns[-1]["speaker"] == s["speaker"] and s["start"] - turns[-1]["end"] <= max_gap:
            turns[-1]["text"] += " " + s["text"]
            turns[-1]["end"] = max(turns[-1]["end"], s["end"])
        else:
            turns.append(dict(s))
    return turns


def _normalize(text: str) -> str:
    return re.sub(r"[^\w ]", "", text.lower())


def _drop_echo(me: list[dict], them: list[dict]) -> list[dict]:
    """Without headphones the mic also hears the recruiter through the speakers. Drop the
    segments of your channel that repeat what the recruiter's channel said at the same time."""
    kept = []
    for m in me:
        overlapping = " ".join(t["text"] for t in them if t["start"] < m["end"] + 1 and t["end"] > m["start"] - 1)
        if overlapping:
            ratio = difflib.SequenceMatcher(None, _normalize(m["text"]), _normalize(overlapping)).ratio()
            words = set(_normalize(m["text"]).split())
            covered = len(words & set(_normalize(overlapping).split())) / max(1, len(words))
            if ratio > 0.6 or covered > 0.8:
                continue
        kept.append(m)
    return kept


def _has_sound(path: Path) -> bool:
    res = _run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"])
    m = re.search(r"max_volume: (-?[\d.]+|-inf) dB", res.stderr)
    return bool(m) and m.group(1) != "-inf" and float(m.group(1)) > -50.0


def transcribe_pair(me_audio: Path | None, them_audio: Path | None, language: str | None = None,
                    model: str = DEFAULT_MODEL, progress=print) -> dict:
    """Your microphone and the call audio recorded as two files (what the app records)."""
    have_them = them_audio is not None and Path(them_audio).exists() and _has_sound(Path(them_audio))
    have_me = me_audio is not None and Path(me_audio).exists()
    if not have_them:
        if not have_me:
            raise SystemExit("No audio was recorded.")
        progress("Transcribing (single microphone: speakers identified afterwards)...")
        return transcribe(Path(me_audio), language, model, mode="single")

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        progress("Transcribing the recruiter...")
        r_them = _whisper(_extract(Path(them_audio), tmpdir / "them.wav", None), language, model)
        language = language or r_them.get("language")
        segments = _clean_segments(r_them, "them")
        if have_me:
            progress("Transcribing your answers...")
            r_me = _whisper(_extract(Path(me_audio), tmpdir / "me.wav", None), language, model)
            segments += _drop_echo(_clean_segments(r_me, "me"), [s for s in segments if s["speaker"] == "them"])
    turns = _merge_turns(segments)
    if not turns:
        raise SystemExit("No speech detected in the recording.")
    return {"language": language or "fr", "mode": "dual", "turns": turns}


def transcribe(audio: Path, language: str | None = None, model: str = DEFAULT_MODEL,
               mode: str = "auto") -> dict:
    """Transcribe one audio/video file. mode: auto | dual (left = you, right = recruiter) | single."""
    audio = Path(audio)
    if not audio.exists():
        raise SystemExit(f"File not found: {audio}")

    if mode == "auto":
        mode = "dual" if _channels(audio) == 2 and _channels_are_distinct(audio) else "single"

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        if mode == "dual":
            them = _extract(audio, tmpdir / "them.wav", "pan=mono|c0=c1")
            me = _extract(audio, tmpdir / "me.wav", "pan=mono|c0=c0")
            r_them = _whisper(them, language, model)
            language = language or r_them.get("language")
            r_me = _whisper(me, language, model)
            them_segs = _clean_segments(r_them, "them")
            segments = them_segs + _drop_echo(_clean_segments(r_me, "me"), them_segs)
        else:
            mono = _extract(audio, tmpdir / "mono.wav", None)
            r = _whisper(mono, language, model)
            language = language or r.get("language")
            segments = _clean_segments(r, "unknown")

    turns = _merge_turns(segments)
    if not turns:
        raise SystemExit("No speech detected in the recording.")
    return {"language": language or "fr", "mode": mode, "turns": turns}


def transcribe_answer(audio: Path, language: str | None, model: str = DEFAULT_MODEL) -> str:
    """Text of one short recording (an answer in a mock interview); "" if nothing was said."""
    audio = Path(audio)
    if not audio.exists() or not _has_sound(audio):
        return ""
    with tempfile.TemporaryDirectory() as tmp:
        mono = _extract(audio, Path(tmp) / "answer.wav", None)
        result = _whisper(mono, language, model)
    return " ".join(seg["text"] for seg in _clean_segments(result, "me")).strip()


def fmt_time(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def transcript_text(transcript: dict, labels: dict[str, str] | None = None) -> str:
    labels = labels or {"me": "CANDIDATE", "them": "RECRUITER", "unknown": "SPEAKER"}
    return "\n".join(
        f"[{fmt_time(t['start'])}] {labels[t['speaker']]}: {t['text']}" for t in transcript["turns"]
    )
