"""Command line entry point.

    interviewer devices                      list microphones / BlackHole
    interviewer record [--system BlackHole]  record an interview, then build the report
    interviewer process <audio-or-video>     build a report from an existing recording
    interviewer report <transcript.json>     re-run the analysis on a saved transcript
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECORDINGS = ROOT / "recordings"
REPORTS = ROOT / "reports"


def _slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:40]


def _from_transcript(transcript: dict, base: Path, context: str, when: datetime) -> Path:
    from .analyze import analyze
    from .report import build_report

    print("Analysing the interview with Claude (this can take 1-3 minutes)...")
    report = analyze(transcript, context)
    base.parent.joinpath(base.name + ".analysis.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")

    parts = [when.strftime("%Y-%m-%d")] + [_slug(report[k]) for k in ("company", "job_title") if report.get(k)]
    stem = "_".join(p for p in parts if p)
    out, n = REPORTS / f"{stem}.docx", 2
    while out.exists():
        out, n = REPORTS / f"{stem}_{n}.docx", n + 1
    build_report(report, transcript, out, when)
    print(f"\nOverall score: {report['overall_score']}/10 — {len(report['qa'])} questions analysed")
    print(f"Report: {out}")
    return out


def _process(audio: Path, args) -> Path:
    from .transcribe import transcribe, transcript_text

    when = datetime.fromtimestamp(audio.stat().st_mtime)
    transcript = transcribe(audio, language=args.lang, model=args.model, mode=args.mode)
    base = REPORTS / "transcripts" / audio.stem
    base.parent.mkdir(parents=True, exist_ok=True)
    base.parent.joinpath(base.name + ".json").write_text(json.dumps(transcript, ensure_ascii=False, indent=2), "utf-8")
    base.parent.joinpath(base.name + ".txt").write_text(transcript_text(transcript), "utf-8")
    print(f"Transcript saved: {base.parent / (base.name + '.txt')}")
    out = _from_transcript(transcript, base, args.context, when)
    if args.delete_audio:
        audio.unlink()
        print(f"Deleted audio: {audio}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(prog="interviewer", description="Record, transcribe and grade job interviews.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("devices", help="List audio input devices")

    def common(p):
        p.add_argument("--lang", choices=["fr", "en"], help="Force the language (default: auto-detect)")
        p.add_argument("--context", default="", help="Company / job / anything useful, e.g. 'Capgemini, Data Engineer, Paris'")
        p.add_argument("--model", default="mlx-community/whisper-large-v3-turbo", help="Whisper model")
        p.add_argument("--mode", choices=["auto", "dual", "single"], default="auto",
                       help="dual = left channel is you, right is the recruiter")
        p.add_argument("--delete-audio", action="store_true", help="Delete the audio once the report is done")

    rec = sub.add_parser("record", help="Record an interview (Ctrl+C to stop), then build the report")
    rec.add_argument("--mic", help="Microphone name or index (default: first non-BlackHole input)")
    rec.add_argument("--system", default="BlackHole",
                     help="Device capturing the call audio (default: BlackHole). Use --system none for in-person.")
    rec.add_argument("--no-process", action="store_true", help="Only record")
    common(rec)

    proc = sub.add_parser("process", help="Build a report from an existing audio/video file")
    proc.add_argument("audio", type=Path)
    common(proc)

    rep = sub.add_parser("report", help="Re-run the analysis from a saved transcript .json")
    rep.add_argument("transcript", type=Path)
    rep.add_argument("--context", default="")

    args = parser.parse_args()

    if args.cmd == "devices":
        from .record import list_audio_devices
        for idx, name in list_audio_devices():
            print(f"  [{idx}] {name}")
    elif args.cmd == "record":
        from .record import list_audio_devices, record
        system = None if str(args.system).lower() in ("none", "") else args.system
        if system and not any(system.lower() in n.lower() for _, n in list_audio_devices()) and not system.isdigit():
            print(f"⚠ '{system}' not found: recording your microphone only (see README to install BlackHole).")
            system = None
        print("Reminder: tell the recruiter you are recording, or ask for their consent.\n")
        audio = record(RECORDINGS, args.mic, system)
        if not args.no_process:
            _process(audio, args)
    elif args.cmd == "process":
        _process(args.audio, args)
    elif args.cmd == "report":
        transcript = json.loads(args.transcript.read_text("utf-8"))
        _from_transcript(transcript, args.transcript.parent / args.transcript.stem, args.context,
                         datetime.fromtimestamp(args.transcript.stat().st_mtime))


if __name__ == "__main__":
    main()
