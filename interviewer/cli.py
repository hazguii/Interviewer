"""Command line (optional — the desktop app does everything).

    interviewer gui                          open the app
    interviewer process <audio-or-video>     analyse an existing recording
    interviewer reanalyse <interview-folder> run Claude again on a saved transcript
    interviewer version
"""
from __future__ import annotations

import argparse
from pathlib import Path

from . import __version__, paths, pipeline


def main() -> None:
    parser = argparse.ArgumentParser(prog="interviewer", description="Record, transcribe and grade job interviews.")
    parser.add_argument("--version", action="version", version=f"interviewer {__version__}")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("gui", help="Open the desktop app (default)")
    sub.add_parser("version", help="Print the version")
    proc = sub.add_parser("process", help="Analyse an existing audio/video file")
    proc.add_argument("audio", type=Path)
    proc.add_argument("--context", default="", help="e.g. 'Capgemini, Data Engineer, Paris'")
    proc.add_argument("--lang", choices=["auto", "fr", "en"], default="auto")
    rep = sub.add_parser("reanalyse", help="Run the analysis again on an interview folder")
    rep.add_argument("folder", type=Path)
    args = parser.parse_args()

    if args.cmd in (None, "gui"):
        from .gui.app import main as gui_main
        raise SystemExit(gui_main())
    if args.cmd == "version":
        print(__version__)
        return
    settings = paths.load_settings()
    if args.cmd == "process":
        iv = pipeline.import_recording(args.audio, args.context, args.lang)
        out = pipeline.run(iv, settings, lambda step, msg: print(msg))
    else:
        out = pipeline.run(pipeline.Interview(args.folder.resolve()), settings, lambda step, msg: print(msg),
                           from_step="analyse")
    print(f"Report: {out}")


if __name__ == "__main__":
    main()
