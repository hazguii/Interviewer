"""Audio capture on macOS with ffmpeg (avfoundation).

Two modes:
  * dual (recommended for video calls): your microphone goes to the LEFT channel and
    the call audio (captured with the BlackHole virtual device) goes to the RIGHT
    channel. Because each speaker has their own channel, we know exactly who said what.
  * single: only one input (e.g. the mic for an in-person interview). Speakers are
    then told apart afterwards by Claude from the conversation itself.
"""
from __future__ import annotations

import re
import shutil
import signal
import subprocess
from datetime import datetime
from pathlib import Path


def _ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise SystemExit("ffmpeg not found. Install it with: brew install ffmpeg")
    return path


def list_audio_devices() -> list[tuple[int, str]]:
    """Return [(index, name)] of avfoundation audio input devices."""
    proc = subprocess.run(
        [_ffmpeg(), "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
        capture_output=True,
        text=True,
    )
    devices: list[tuple[int, str]] = []
    in_audio = False
    for line in proc.stderr.splitlines():
        if "AVFoundation audio devices" in line:
            in_audio = True
            continue
        if "AVFoundation video devices" in line:
            in_audio = False
            continue
        if in_audio:
            m = re.search(r"\[(\d+)\] (.+)$", line)
            if m:
                devices.append((int(m.group(1)), m.group(2).strip()))
    return devices


def find_device(name_or_index: str | int | None, devices: list[tuple[int, str]]) -> int | None:
    if name_or_index is None or name_or_index == "":
        return None
    if isinstance(name_or_index, int) or str(name_or_index).isdigit():
        return int(name_or_index)
    needle = str(name_or_index).lower()
    for idx, name in devices:
        if needle in name.lower():
            return idx
    raise SystemExit(f"No audio device matching '{name_or_index}'. Run: interviewer devices")


def record(out_dir: Path, mic: str | int | None, system: str | int | None) -> Path:
    """Record until Ctrl+C. Returns the path of the .wav file."""
    devices = list_audio_devices()
    mic_idx = find_device(mic, devices)
    if mic_idx is None:
        # Skip virtual devices (BlackHole, Teams/Zoom loopback...); prefer the built-in mic.
        virtual = ("blackhole", "teams", "zoom", "loopback", "aggregate", "multi-output", "iphone")
        real = [(i, n) for i, n in devices if not any(v in n.lower() for v in virtual)]
        mic_idx = next((i for i, n in real if "macbook" in n.lower()), real[0][0] if real else 0)
    sys_idx = find_device(system, devices)

    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"interview_{datetime.now():%Y-%m-%d_%H-%M}.wav"

    name = dict(devices)
    cmd = [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
           "-f", "avfoundation", "-i", f":{mic_idx}"]
    if sys_idx is not None:
        cmd += ["-f", "avfoundation", "-i", f":{sys_idx}",
                "-filter_complex",
                "[0:a]aformat=channel_layouts=mono,aresample=16000[me];"
                "[1:a]aformat=channel_layouts=mono,aresample=16000[them];"
                "[me][them]amerge=inputs=2[a]",
                "-map", "[a]"]
        print(f"Recording in DUAL mode\n  LEFT  = you      ({name.get(mic_idx, mic_idx)})\n"
              f"  RIGHT = recruiter ({name.get(sys_idx, sys_idx)})")
    else:
        cmd += ["-ac", "1", "-ar", "16000"]
        print(f"Recording in SINGLE mode from: {name.get(mic_idx, mic_idx)}\n"
              "  (Speakers will be inferred from the conversation.)")
    cmd += ["-c:a", "pcm_s16le", str(out)]

    print(f"Saving to {out}\nPress Ctrl+C to stop the recording.\n")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        proc.wait()
    except KeyboardInterrupt:
        # ffmpeg got SIGINT too (same process group) and finalises the file; give it time.
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.send_signal(signal.SIGTERM)
            proc.wait()
    if not out.exists() or out.stat().st_size < 1024:
        raise SystemExit("Recording failed or is empty. Check microphone permissions for your terminal "
                         "(System Settings > Privacy & Security > Microphone).")
    print(f"\nRecording saved: {out}")
    return out
