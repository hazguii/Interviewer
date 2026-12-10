"""The main screen: pick devices, press Start, everything else happens by itself."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QProgressBar, QPushButton, QVBoxLayout, QWidget)

from .. import paths, pipeline
from .audio import DeviceWatcher, Recorder
from .macos import open_file, reveal_in_finder
from .ui import grow_form, wide_combo, theme

TRANSPORT = {"bluetooth": "Bluetooth", "usb": "USB", "builtin": "built-in", "virtual": "virtual",
             "continuity": "iPhone", "aggregate": "aggregate"}

STEP_LABELS = [("record", "Recording"), ("transcribe", "Transcription"),
               ("analyse", "AI analysis"), ("report", "Report")]


def _device_label(d: dict) -> str:
    kind = TRANSPORT.get(d.get("transport", ""), "")
    return f"{d['name']}  ({kind})" if kind else d["name"]


class LevelMeter(QProgressBar):
    def __init__(self):
        super().__init__()
        self.setRange(0, 100)
        self.setTextVisible(False)
        self.setFixedHeight(10)

    def set_level(self, peak: float):
        # perceptual scale: -50 dB .. 0 dB
        import math
        db = 20 * math.log10(max(peak, 1e-5))
        self.setValue(int(max(0.0, min(1.0, (db + 50) / 50)) * 100))


class StepRow(QWidget):
    GLYPH = {"waiting": "○", "active": "◉", "done": "✓", "error": "✕"}
    COLOR = {"waiting": "#9e9e9e", "active": "#1565c0", "done": "#2e7d32", "error": "#c62828"}

    def __init__(self, title: str):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        self.icon = QLabel()
        self.icon.setFixedWidth(22)
        self.title = QLabel(title)
        self.detail = QLabel()
        self.detail.setStyleSheet(theme("color:#666"))
        lay.addWidget(self.icon)
        lay.addWidget(self.title)
        lay.addWidget(self.detail, 1)
        self.set_state("waiting")

    def set_state(self, state: str, detail: str = ""):
        self.icon.setText(self.GLYPH[state])
        self.icon.setStyleSheet(theme(f"color:{self.COLOR[state]}; font-size:16px; font-weight:bold"))
        self.title.setStyleSheet("font-weight:bold" if state == "active" else "")
        self.detail.setText(detail)


class InterviewTab(QWidget):
    recording_finished = Signal(object)    # pipeline.Interview
    status_message = Signal(str)

    def __init__(self, settings: dict, queue, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.queue = queue
        self.current: pipeline.Interview | None = None
        self.other_busy = lambda: False   # set by the main window (mock interview running)
        self.shown_interview: str | None = None
        self.recorder = Recorder(self)
        self.recorder.started.connect(self._on_started)
        self.recorder.level.connect(self._on_level)
        self.recorder.finished.connect(self._on_recorder_finished)
        self._t0 = 0.0
        self._last_sound = 0.0
        self._heard = False
        self._them_heard = False
        self._auto_stopped = False

        root = QVBoxLayout(self)

        # --- devices -------------------------------------------------------------------
        box = QGroupBox("Audio")
        form = grow_form(QFormLayout(box))
        self.mic = wide_combo()
        self.system = wide_combo()
        self.output = wide_combo()
        for c in (self.mic, self.system, self.output):
            c.currentIndexChanged.connect(self._save_devices)
        form.addRow("Your microphone", self.mic)
        form.addRow("Call audio", self.system)
        form.addRow("You listen on", self.output)
        self.device_note = QLabel()
        self.device_note.setStyleSheet(theme("color:#1565c0"))
        self.device_note.setWordWrap(True)
        form.addRow("", self.device_note)
        root.addWidget(box)

        # --- interview info ------------------------------------------------------------
        box2 = QGroupBox("Interview")
        form2 = grow_form(QFormLayout(box2))
        self.context = QLineEdit()
        self.context.setPlaceholderText("Company, position, round… e.g. Capgemini – Data Engineer – 2nd interview")
        self.language = QComboBox()
        for label, value in (("Detect automatically", "auto"), ("French", "fr"), ("English", "en")):
            self.language.addItem(label, value)
        self.language.setCurrentIndex(max(0, self.language.findData(settings.get("language", "auto"))))
        self.language.currentIndexChanged.connect(
            lambda: self._set("language", self.language.currentData()))
        form2.addRow("Context (optional)", self.context)
        form2.addRow("Language", self.language)
        root.addWidget(box2)

        # --- start / stop --------------------------------------------------------------
        self.button = QPushButton("●  Start interview")
        self.button.setMinimumHeight(54)
        self.button.clicked.connect(self.toggle)
        self._style_button(False)
        root.addWidget(self.button)

        meters = grow_form(QFormLayout())
        self.me_meter, self.them_meter = LevelMeter(), LevelMeter()
        meters.addRow("You", self.me_meter)
        meters.addRow("Recruiter", self.them_meter)
        self.timer_label = QLabel("00:00")
        self.timer_label.setAlignment(Qt.AlignCenter)
        self.timer_label.setStyleSheet("font-size:22px")
        root.addWidget(self.timer_label)
        root.addLayout(meters)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(theme("color:#e65100"))
        root.addWidget(self.hint)

        # --- pipeline steps --------------------------------------------------------------
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        root.addWidget(line)
        self.steps = {key: StepRow(title) for key, title in STEP_LABELS}
        for row in self.steps.values():
            root.addWidget(row)
        result = QHBoxLayout()
        self.result_label = QLabel()
        self.result_label.setStyleSheet("font-size:15px; font-weight:bold")
        self.open_btn = QPushButton("Open report")
        self.finder_btn = QPushButton("Show in Finder")
        self.open_btn.clicked.connect(lambda: self._last_report and open_file(self._last_report))
        self.finder_btn.clicked.connect(lambda: self._last_report and reveal_in_finder(self._last_report))
        self.open_btn.hide()
        self.finder_btn.hide()
        result.addWidget(self.result_label, 1)
        result.addWidget(self.open_btn)
        result.addWidget(self.finder_btn)
        root.addLayout(result)
        root.addStretch(1)
        self._last_report = None

        self.clock = QTimer(self)
        self.clock.timeout.connect(self._tick)

        self.watcher = DeviceWatcher(self)
        self.watcher.changed.connect(self._on_devices)
        self._known_uids: set[str] | None = None
        self._populating = False

    # --- settings helpers -------------------------------------------------------------------
    def _set(self, key, value):
        self.settings[key] = value
        paths.save_settings(self.settings)

    def _save_devices(self):
        if self._populating:
            return
        for key, combo in (("mic", self.mic), ("system", self.system), ("output", self.output)):
            if combo.currentData() is not None:
                self.settings[key] = combo.currentData()
        paths.save_settings(self.settings)

    # --- devices ------------------------------------------------------------------------------
    def _on_devices(self, devices: dict):
        inputs, outputs = devices.get("inputs", []), devices.get("outputs", [])
        uids = {d["uid"] for d in inputs + outputs}
        notes = []
        if self._known_uids is not None:
            for d in inputs + outputs:
                if d["uid"] not in self._known_uids:
                    notes.append(f"Connected: {d['name']}")
                    self._known_uids.add(d["uid"])
            gone = self._known_uids - uids
            for key in ("mic", "system", "output"):
                if self.settings.get(key) in gone:
                    notes.append("Your selected device was disconnected — using the macOS default.")
                    if self.recorder.running and key in ("mic", "system"):
                        self.hint.setText("A recording device was disconnected during the interview: "
                                          "that side may be missing from the end of the recording.")
                    self.settings[key] = "default" if key != "system" else "tap"
        self._known_uids = set(uids)

        self._populating = True
        def_in = next((d["name"] for d in inputs if d.get("default")), "")
        def_out = next((d["name"] for d in outputs if d.get("default")), "")
        mic_inputs = [d for d in inputs if d.get("transport") not in ("virtual", "aggregate")]

        self.mic.clear()
        self.mic.addItem(f"macOS default  ({def_in})" if def_in else "macOS default", "default")
        for d in mic_inputs:
            self.mic.addItem(_device_label(d), d["uid"])

        self.system.clear()
        self.system.addItem("Sound played by this Mac — Teams, WhatsApp, Meet, Zoom… (recommended)", "tap")
        self.system.addItem("None — in-person interview (microphone only)", "none")
        for d in inputs:
            if d.get("transport") in ("virtual", "aggregate"):
                self.system.addItem(f"Input device: {d['name']}", d["uid"])

        self.output.clear()
        self.output.addItem(f"macOS default  ({def_out})" if def_out else "macOS default", "default")
        for d in outputs:
            if d.get("transport") not in ("virtual", "aggregate"):
                self.output.addItem(_device_label(d), d["uid"])

        for key, combo, fallback in (("mic", self.mic, "default"), ("system", self.system, "tap"),
                                     ("output", self.output, "default")):
            idx = combo.findData(self.settings.get(key, fallback))
            combo.setCurrentIndex(idx if idx >= 0 else max(0, combo.findData(fallback)))
        self._populating = False
        self._save_devices()
        self.device_note.setText("  ".join(notes[-2:]))
        if notes:
            QTimer.singleShot(8000, lambda: self.device_note.setText(""))

    # --- recording ------------------------------------------------------------------------------
    def toggle(self):
        if self.recorder.running:
            self.stop()
        else:
            self.start()

    def start(self):
        if self.other_busy():
            self.hint.setText("A mock interview is running in the Mock interview tab. End it first.")
            return
        try:
            self.current = pipeline.new_interview(self.context.text().strip(), self.language.currentData())
        except Exception as e:
            self.hint.setText(str(e))
            return
        self.shown_interview = self.current.id
        for row in self.steps.values():
            row.set_state("waiting")
        self.steps["record"].set_state("active", "starting…")
        self.result_label.setText("")
        self.open_btn.hide()
        self.finder_btn.hide()
        self.hint.setText("")
        self._auto_stopped = False
        self.recorder.start(self.current.folder, self.mic.currentData(), self.system.currentData(),
                            self.output.currentData())
        self.button.setEnabled(False)

    def _on_started(self):
        self._t0 = self._last_sound = time.monotonic()
        self._heard = self._them_heard = False
        self.clock.start(1000)
        self.button.setEnabled(True)
        self.button.setText("■  Stop — and analyse")
        self._style_button(True)
        for c in (self.mic, self.system, self.output, self.language):
            c.setEnabled(False)
        self.steps["record"].set_state("active", "recording — press Stop when the interview is over")
        self.status_message.emit("Recording…")

    def stop(self):
        self.button.setEnabled(False)
        self.steps["record"].set_state("active", "finishing…")
        self.recorder.stop()

    def _on_level(self, me: float, them: float):
        self.me_meter.set_level(me)
        self.them_meter.set_level(them)
        if max(me, them) > 0.02:
            self._last_sound = time.monotonic()
            self._heard = True
        if them > 0.01:
            self._them_heard = True

    def _tick(self):
        elapsed = int(time.monotonic() - self._t0)
        self.timer_label.setText(f"{elapsed // 3600:d}:{elapsed % 3600 // 60:02d}:{elapsed % 60:02d}"
                                 if elapsed >= 3600 else f"{elapsed // 60:02d}:{elapsed % 60:02d}")
        if (elapsed == 30 and not self._them_heard and self.system.currentData() != "none"):
            self.hint.setText("No sound from the call yet. That is normal if the call has not started. "
                              "Otherwise check that the call plays on this Mac, and that Interviewer is allowed in "
                              "System Settings › Privacy & Security › Screen & System Audio Recording.")
        if self._them_heard and "No sound from the call" in self.hint.text():
            self.hint.setText("")
        silence = time.monotonic() - self._last_sound
        if (self.settings.get("auto_stop") and self._heard
                and silence > 60 * float(self.settings.get("auto_stop_minutes", 2))):
            self._auto_stopped = True
            self.stop()
        if elapsed > 4 * 3600:  # safety net
            self.stop()

    def _on_recorder_finished(self, ok: bool, error: str):
        self.clock.stop()
        self.me_meter.set_level(0)
        self.them_meter.set_level(0)
        self.button.setEnabled(True)
        self.button.setText("●  Start interview")
        self._style_button(False)
        for c in (self.mic, self.system, self.output, self.language):
            c.setEnabled(True)
        iv = self.current
        if iv is None:
            return
        has_audio = any(p.stat().st_size > 8192 for p in iv.audio_files())
        if not ok and not has_audio:
            self.steps["record"].set_state("error", error or "recording failed")
            iv.update(status="error", error=error or "recording failed")
            self.recording_finished.emit(iv)
            return
        detail = "stopped automatically after silence" if self._auto_stopped else "done"
        self.steps["record"].set_state("done", f"{self.timer_label.text()} — {detail}")
        self.steps["transcribe"].set_state("active", "waiting for the previous interview…"
                                           if self.queue.pool.activeThreadCount() else "starting…")
        self.queue.submit(iv, self.settings)
        self.recording_finished.emit(iv)

    # --- pipeline progress (from the queue) ------------------------------------------------------
    def on_progress(self, interview_id: str, step: str, message: str):
        if interview_id != self.shown_interview:
            return
        order = [k for k, _ in STEP_LABELS]
        if step in order:
            for k in order[1:order.index(step)]:
                self.steps[k].set_state("done")
            self.steps[step].set_state("active", message)

    def on_done(self, interview_id: str, report: str):
        if interview_id != self.shown_interview:
            return
        for k, _ in STEP_LABELS:
            self.steps[k].set_state("done", "" if k != "record" else self.steps[k].detail.text())
        iv = pipeline.Interview(paths.INTERVIEWS / interview_id)
        meta = iv.meta
        self._last_report = report
        what = " – ".join(x for x in (meta.get("company"), meta.get("job_title")) if x)
        self.result_label.setText(f"Score {meta.get('score')}/10 · {meta.get('questions', 0)} questions"
                                  + (f" · {what}" if what else ""))
        self.open_btn.show()
        self.finder_btn.show()

    def on_failed(self, interview_id: str, error: str):
        if interview_id != self.shown_interview:
            return
        step = pipeline.Interview(paths.INTERVIEWS / interview_id).meta.get("step", "transcribe")
        if step in self.steps:
            self.steps[step].set_state("error", error[:200])
        self.result_label.setText("Something went wrong — you can retry from the History tab.")

    def _style_button(self, recording: bool):
        color = "#c62828" if recording else "#2e7d32"
        self.button.setStyleSheet(
            f"QPushButton {{ background:{color}; color:white; font-size:17px; font-weight:bold;"
            f" border-radius:8px; }} QPushButton:disabled {{ background:#9e9e9e; }}")

    def shutdown(self):
        self.recorder.stop()
        self.watcher.stop()
