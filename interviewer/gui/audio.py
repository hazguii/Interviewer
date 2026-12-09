"""Qt wrappers around the native `audiotap` helper."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Signal

from .. import paths


class DeviceWatcher(QObject):
    """Emits `changed` with {"inputs": [...], "outputs": [...]} at start and whenever a device
    is plugged or unplugged, or the macOS default device changes."""

    changed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.devices: dict = {"inputs": [], "outputs": []}
        self.proc = QProcess(self)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.start(str(paths.helper_binary()), ["devices", "--watch"])

    def _read(self):
        while self.proc.canReadLine():
            line = bytes(self.proc.readLine()).decode("utf-8", "ignore").strip()
            try:
                self.devices = json.loads(line)
            except json.JSONDecodeError:
                continue
            self.changed.emit(self.devices)

    def stop(self):
        self.proc.closeWriteChannel()  # the helper exits when stdin closes
        if not self.proc.waitForFinished(1500):
            self.proc.kill()


class Recorder(QObject):
    """Records the microphone and the call audio into a folder (me.caf / them.caf)."""

    started = Signal()
    level = Signal(float, float)       # me, them (peak 0..1)
    finished = Signal(bool, str)       # ok, error message

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc: QProcess | None = None
        self._stderr = ""

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.state() != QProcess.NotRunning

    def start(self, folder: Path, mic: str, system: str, output: str):
        self._stderr = ""
        self.proc = QProcess(self)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.readyReadStandardError.connect(
            lambda: setattr(self, "_stderr", self._stderr + bytes(self.proc.readAllStandardError()).decode("utf-8", "ignore")))
        self.proc.finished.connect(self._done)
        self.proc.errorOccurred.connect(lambda e: self._stderr or setattr(self, "_stderr", f"Helper error: {e}"))
        self.proc.start(str(paths.helper_binary()),
                        ["record", "--dir", str(folder), "--mic", mic, "--system", system, "--output", output])

    def _read(self):
        while self.proc and self.proc.canReadLine():
            line = bytes(self.proc.readLine()).decode("utf-8", "ignore").strip()
            if line == "ready":
                self.started.emit()
            elif line.startswith("level "):
                try:
                    _, a, b = line.split()
                    self.level.emit(float(a), float(b))
                except ValueError:
                    pass

    def _done(self, code, status):
        err = self._stderr.strip().removeprefix("error: ")
        self.finished.emit(code == 0 and status == QProcess.NormalExit, err)

    def stop(self):
        if self.running:
            self.proc.terminate()  # SIGTERM: the helper closes the files cleanly
