"""Mock interview tab: describe the job, press Start, and talk with an AI recruiter by voice.

Loop: the AI writes the recruiter's next line -> macOS speaks it -> your microphone records until you
stop talking (or press Space) -> Whisper transcribes the answer -> back to the AI. At the end the
conversation is analysed like a real interview and a Word report is produced."""
from __future__ import annotations

import html
import shutil
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QSizePolicy, QSpinBox, QTextBrowser, QVBoxLayout,
                               QWidget)

from .. import mock, paths, pipeline
from .audio import Recorder
from .interview_tab import LevelMeter, _device_label
from .macos import open_file
from .ui import grow_form, wide_combo, theme
from .workers import run_task

SPEECH_LEVEL = 0.015         # mic peak above this = you are speaking (about -36 dB)
MAX_ANSWER_SECONDS = 6 * 60
SPEEDS = [("Normal", 0), ("Slower", 155), ("Faster", 215)]
SORRY = {"fr": "Pardon, je ne vous ai pas bien entendu. Pouvez-vous répéter, s'il vous plaît ?",
         "en": "Sorry, I didn't catch that. Could you say it again, please?"}


class Speaker(QObject):
    """Speaks text with the macOS `say` command."""

    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc: QProcess | None = None
        self._retry_args: list[str] | None = None
        self._stopped = False

    def speak(self, text: str, voice: str = "", device: str = "", rate: int = 0):
        self.stop()
        self._stopped = False
        base = (["-v", voice] if voice else []) + (["-r", str(rate)] if rate else [])
        text = text.lstrip("- ")
        args = base + (["-a", device] if device else []) + [text]
        self._retry_args = base + [text] if device else None  # without the device, if it is refused
        self._start(args)

    def _start(self, args):
        self.proc = QProcess(self)
        self.proc.finished.connect(self._done)
        self.proc.start("say", args)

    def _done(self, code, status):
        if code != 0 and self._retry_args and not self._stopped:
            args, self._retry_args = self._retry_args, None
            self._start(args)
            return
        if not self._stopped:
            self.finished.emit()

    @property
    def speaking(self) -> bool:
        return self.proc is not None and self.proc.state() != QProcess.NotRunning

    def stop(self):
        if self.speaking:
            self._stopped = True
            self.proc.kill()
            self.proc.waitForFinished(1000)


class MockTab(QWidget):
    interview_saved = Signal(object)   # pipeline.Interview
    status_message = Signal(str)

    def __init__(self, settings: dict, queue, device_changes: Signal, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.queue = queue
        self.other_busy = lambda: False   # set by the main window (real interview recording)
        self.state = "idle"
        self.turns: list[dict] = []
        self.session = 0
        self._outputs: dict[str, str] = {}
        self._work_dir: Path | None = None
        self._answer_no = 0
        self._last_question = ""
        self._pending_step = None
        self._saved_id: str | None = None
        self._end_after = False
        self._discard = False
        self._last_report: str | None = None

        self.recorder = Recorder(self)
        self.recorder.started.connect(self._on_listening)
        self.recorder.level.connect(self._on_level)
        self.recorder.finished.connect(self._on_answer_recorded)
        self.speaker = Speaker(self)
        self.speaker.finished.connect(self._on_spoken)
        self.clock = QTimer(self)
        self.clock.setInterval(200)
        self.clock.timeout.connect(self._tick)

        root = QVBoxLayout(self)

        # --- the job -------------------------------------------------------------------------
        self.setup = QGroupBox("The job you are practising for")
        form = QFormLayout(self.setup)
        grow_form(form)
        self.job_title = QLineEdit(settings.get("mock_job_title", ""))
        self.job_title.setPlaceholderText("e.g. Développeur Java Spring – Capgemini")
        self.job = QPlainTextEdit(settings.get("mock_job", ""))
        self.job.setPlaceholderText("Paste the job ad or describe the position: company, missions, required skills, "
                                    "seniority, location, contract… The more detail, the more realistic the questions.")
        self.job.setMinimumHeight(90)
        self.job.setMaximumHeight(140)
        form.addRow("Position", self.job_title)
        form.addRow("Description", self.job)

        row = QHBoxLayout()
        self.style = QComboBox()
        for label, value in (("Mixed", "mixed"), ("HR screening", "hr"), ("Technical / manager", "technical")):
            self.style.addItem(label, value)
        self.tone = QComboBox()
        for label, value in (("Neutral", "neutral"), ("Friendly", "friendly"), ("Demanding", "demanding")):
            self.tone.addItem(label, value)
        self.questions = QSpinBox()
        self.questions.setRange(3, 20)
        self.questions.setValue(int(settings.get("mock_questions", 8)))
        self.questions.setSuffix(" questions")
        self.language = QComboBox()
        self.language.addItem("French", "fr")
        self.language.addItem("English", "en")
        for combo, key, default in ((self.style, "mock_style", "mixed"), (self.tone, "mock_tone", "neutral"),
                                    (self.language, "mock_language", "fr")):
            combo.setCurrentIndex(max(0, combo.findData(settings.get(key, default))))
        for w in (QLabel("Type"), self.style, QLabel("Tone"), self.tone, QLabel("Length"), self.questions,
                  QLabel("Language"), self.language):
            row.addWidget(w)
        row.addStretch(1)
        form.addRow("Interview", row)

        row2 = QHBoxLayout()
        self.voice = wide_combo(18)
        self.speed = QComboBox()
        for label, value in SPEEDS:
            self.speed.addItem(label, value)
        self.speed.setCurrentIndex(max(0, self.speed.findData(settings.get("mock_speed", 0))))
        test_voice = QPushButton("Listen")
        test_voice.clicked.connect(self._test_voice)
        row2.addWidget(self.voice, 1)
        row2.addWidget(QLabel("Speed"))
        row2.addWidget(self.speed)
        row2.addWidget(test_voice)
        form.addRow("Recruiter voice", row2)

        self.mic = wide_combo()
        self.output = wide_combo()
        form.addRow("Your microphone", self.mic)
        form.addRow("Recruiter speaks on", self.output)

        row3 = QHBoxLayout()
        self.auto_end = QCheckBox("End my answer automatically after")
        self.auto_end.setChecked(settings.get("mock_auto_end", True))
        self.silence = QSpinBox()
        self.silence.setRange(2, 10)
        self.silence.setValue(int(settings.get("mock_silence", 3)))
        self.silence.setSuffix(" s of silence")
        self.show_text = QCheckBox("Show the questions on screen")
        self.show_text.setChecked(settings.get("mock_show_text", True))
        for w in (self.auto_end, self.silence):
            row3.addWidget(w)
        row3.addSpacing(16)
        row3.addWidget(self.show_text)
        row3.addStretch(1)
        form.addRow("Answers", row3)
        root.addWidget(self.setup)

        # --- the session ---------------------------------------------------------------------
        self.start_btn = QPushButton("●  Start the mock interview")
        self.start_btn.setMinimumHeight(50)
        self.start_btn.clicked.connect(self.toggle)
        self._style_start(False)
        root.addWidget(self.start_btn)

        self.status = QLabel("Describe the job, then press Start. Use headphones if you can.")
        self.status.setStyleSheet(theme("font-size:15px; font-weight:bold; color:#555"))
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.question = QLabel()
        self.question.setWordWrap(True)
        self.question.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.question.setStyleSheet("font-size:17px; padding:10px; background:#eef4fb; border-radius:8px;"
                                    " color:#0d2b45")
        self.question.hide()
        root.addWidget(self.question)

        controls = QHBoxLayout()
        self.meter = LevelMeter()
        self.meter.setFixedHeight(14)
        self.meter.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.done_btn = QPushButton("I've finished my answer  (Space)")
        self.done_btn.clicked.connect(self.finish_answer)
        self.repeat_btn = QPushButton("Repeat the question")
        self.repeat_btn.clicked.connect(self.repeat_question)
        self.retry_btn = QPushButton("Retry")
        self.retry_btn.clicked.connect(self._retry)
        controls.addWidget(QLabel("You"))
        controls.addWidget(self.meter, 1)
        for b in (self.done_btn, self.repeat_btn, self.retry_btn):
            controls.addWidget(b)
        root.addLayout(controls)

        self.log = QTextBrowser()
        self.log.setMinimumHeight(120)
        root.addWidget(self.log, 1)

        result = QHBoxLayout()
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.open_btn = QPushButton("Open report")
        self.open_btn.clicked.connect(lambda: self._last_report and open_file(self._last_report))
        self.open_btn.hide()
        result.addWidget(self.result, 1)
        result.addWidget(self.open_btn)
        root.addLayout(result)

        self.space = QShortcut(QKeySequence(Qt.Key_Space), self)
        self.space.setContext(Qt.WidgetWithChildrenShortcut)
        self.space.activated.connect(self.finish_answer)

        self.language.currentIndexChanged.connect(self._fill_voices)
        self._fill_voices()
        for w in (self.style, self.tone, self.language, self.speed, self.voice, self.mic, self.output):
            w.currentIndexChanged.connect(self._save)
        for w in (self.questions, self.silence):
            w.valueChanged.connect(self._save)
        for w in (self.auto_end, self.show_text):
            w.toggled.connect(self._save)
        self.show_text.toggled.connect(lambda on: self.question.setVisible(on and bool(self.question.text())))
        device_changes.connect(self._on_devices)
        queue.done.connect(self._on_report_done)
        queue.failed.connect(self._on_report_failed)
        queue.progress.connect(self._on_report_progress)
        self._set_state("idle")

    # --- settings --------------------------------------------------------------------------------
    def _save(self):
        s = self.settings
        s.update(mock_job_title=self.job_title.text().strip(), mock_job=self.job.toPlainText().strip(),
                 mock_style=self.style.currentData(), mock_tone=self.tone.currentData(),
                 mock_questions=self.questions.value(), mock_language=self.language.currentData(),
                 mock_speed=self.speed.currentData(), mock_auto_end=self.auto_end.isChecked(),
                 mock_silence=self.silence.value(), mock_show_text=self.show_text.isChecked())
        if self.voice.currentData():
            s[f"mock_voice_{self.language.currentData()}"] = self.voice.currentData()
        if self.mic.currentData() is not None:
            s["mock_mic"] = self.mic.currentData()
        if self.output.currentData() is not None:
            s["mock_output"] = self.output.currentData()
        paths.save_settings(s)

    def _fill_voices(self):
        lang = self.language.currentData()
        self.voice.blockSignals(True)
        self.voice.clear()
        found = mock.voices(lang)
        for name, locale in found:
            quality = "" if ("Premium" in name or "Enhanced" in name) else " · basic quality"
            self.voice.addItem(f"{name}  ({locale}){quality}", name)
        if not found:
            self.voice.addItem("macOS default voice", "")
        wanted = self.settings.get(f"mock_voice_{lang}")
        self.voice.setCurrentIndex(max(0, self.voice.findData(wanted)) if wanted else 0)
        self.voice.blockSignals(False)
        self.voice.setToolTip("Better voices: System Settings › Accessibility › Spoken Content › System voice › "
                              "Manage Voices… then download a Premium or Enhanced voice (e.g. Thomas, Audrey, Ava).")

    def _on_devices(self, devices: dict):
        inputs = [d for d in devices.get("inputs", []) if d.get("transport") not in ("virtual", "aggregate")]
        outputs = [d for d in devices.get("outputs", []) if d.get("transport") not in ("virtual", "aggregate")]
        self._outputs = {d["uid"]: d["name"] for d in outputs}
        for combo, items, key in ((self.mic, inputs, "mock_mic"), (self.output, outputs, "mock_output")):
            current = combo.currentData() or self.settings.get(key, "default")
            default = next((d["name"] for d in items if d.get("default")), "")
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(f"macOS default  ({default})" if default else "macOS default", "default")
            for d in items:
                combo.addItem(_device_label(d), d["uid"])
            combo.setCurrentIndex(max(0, combo.findData(current)))
            combo.blockSignals(False)

    def _voice_args(self) -> dict:
        return {"voice": self.voice.currentData() or "", "rate": int(self.speed.currentData() or 0),
                "device": self._outputs.get(self.output.currentData(), "")}

    def _test_voice(self):
        if self.state != "idle":
            return
        text = ("Bonjour, je suis le recruteur. Pouvez-vous vous présenter ?" if self.language.currentData() == "fr"
                else "Hello, I'm the recruiter. Could you tell me about yourself?")
        self.speaker.speak(text, **self._voice_args())

    # --- states ----------------------------------------------------------------------------------
    STATUS = {
        "idle": ("Describe the job, then press Start. Use headphones if you can.", "#555"),
        "thinking": ("The recruiter is thinking…", "#6a1b9a"),
        "speaking": ("The recruiter is speaking…", "#1565c0"),
        "starting_mic": ("Opening your microphone…", "#555"),
        "listening": ("Your turn: answer out loud.", "#2e7d32"),
        "transcribing": ("Writing down your answer…", "#555"),
        "error": ("", "#c62828"),
    }

    def _set_state(self, state: str, message: str = ""):
        self.state = state
        text, color = self.STATUS.get(state, ("", "#555"))
        self.status.setText(message or text)
        self.status.setStyleSheet(theme(f"font-size:15px; font-weight:bold; color:{color}"))
        running = state != "idle"
        self.setup.setEnabled(not running)
        self.done_btn.setEnabled(state == "listening")
        self.repeat_btn.setEnabled(state == "listening" and bool(self._last_question))
        self.retry_btn.setVisible(state == "error")
        self.space.setEnabled(state == "listening")
        self._style_start(running)
        if state == "listening":
            self.done_btn.setFocus()
        if state != "listening":
            self.meter.set_level(0)

    def _style_start(self, running: bool):
        self.start_btn.setText("■  End the interview" if running else "●  Start the mock interview")
        color = "#c62828" if running else "#2e7d32"
        self.start_btn.setStyleSheet(
            f"QPushButton {{ background:{color}; color:white; font-size:16px; font-weight:bold;"
            f" border-radius:8px; }} QPushButton:disabled {{ background:#9e9e9e; }}")

    def _add_log(self, speaker: str, text: str):
        who = "Recruiter" if speaker == "them" else "You"
        color = theme("#1565c0" if speaker == "them" else "#2e7d32")
        self.log.append(f"<p><b style='color:{color}'>{who}:</b> {html.escape(text)}</p>")

    # --- session ---------------------------------------------------------------------------------
    def toggle(self):
        if self.state == "idle":
            self.start()
        else:
            self.end()

    def start(self):
        self._save()
        if not self.job.toPlainText().strip() and not self.job_title.text().strip():
            self.status.setText("Describe the position first (at least its title).")
            self.status.setStyleSheet(theme("font-size:15px; font-weight:bold; color:#c62828"))
            return
        if self.other_busy():
            self.status.setText("An interview is being recorded in the Interview tab. Stop it first.")
            self.status.setStyleSheet(theme("font-size:15px; font-weight:bold; color:#c62828"))
            return
        self.session += 1
        self._end_after = False
        self.turns = []
        self._answer_no = 0
        self._last_question = ""
        self._saved_id = self._last_report = None
        self.open_btn.hide()
        self.result.setText("")
        self.log.clear()
        self.question.clear()
        self.question.hide()
        paths.ensure_data()
        self._work_dir = Path(tempfile.mkdtemp(prefix="mock_", dir=paths.DATA))
        self._t0 = time.monotonic()
        self._ask_recruiter()

    def _now(self) -> float:
        return round(time.monotonic() - self._t0, 1)

    def _ask_recruiter(self):
        self._pending_step = self._ask_recruiter
        self._set_state("thinking")
        session = self.session
        job = f"Position: {self.job_title.text().strip()}\n\n{self.job.toPlainText().strip()}"
        args = (job, self.language.currentData(), self.style.currentData(), self.tone.currentData(),
                self.questions.value(), list(self.turns))

        def ok(result):
            if session != self.session or self.state != "thinking":
                return
            self._speak_recruiter(result["say"], result["end_interview"])

        def err(msg):
            if session == self.session and self.state == "thinking":
                self._set_state("error", f"The recruiter could not answer: {msg}")

        run_task(lambda: mock.recruiter_turn(*args), ok, err, self)

    def _speak_recruiter(self, text: str, final: bool = False, record: bool = True):
        if not text:
            text = SORRY[self.language.currentData()]
        if record:
            self.turns.append({"speaker": "them", "start": self._now(), "end": self._now(), "text": text})
            self._add_log("them", text)
            self._last_question = text
        self._final = final
        self.question.setText(text)
        self.question.setVisible(self.show_text.isChecked())
        self._set_state("speaking")
        self.speaker.speak(text, **self._voice_args())

    def _on_spoken(self):
        if self.state != "speaking":
            return
        if self.turns and self.turns[-1]["speaker"] == "them":
            self.turns[-1]["end"] = self._now()
        if self._final:
            self._finish_session()
            return
        self._listen()

    def _listen(self):
        self._answer_no += 1
        self._answer_dir = self._work_dir / f"answer_{self._answer_no:02d}"
        self._answer_dir.mkdir(parents=True, exist_ok=True)
        self._discard = False
        self._set_state("starting_mic")
        self.recorder.start(self._answer_dir, self.mic.currentData() or "default", "none", "default")

    def _on_listening(self):
        if self.state != "starting_mic":
            return
        now = time.monotonic()
        self._listen_t0, self._last_voice, self._speech_frames = now, now, 0
        self._answer_start = self._now()
        self._set_state("listening")
        self.clock.start()

    def _on_level(self, me: float, _them: float):
        if self.state != "listening":
            return
        self.meter.set_level(me)
        if me > SPEECH_LEVEL:
            self._speech_frames += 1
            self._last_voice = time.monotonic()

    def _tick(self):
        if self.state != "listening":
            self.clock.stop()
            return
        now = time.monotonic()
        quiet = now - self._last_voice
        limit = self.silence.value()
        if self._speech_frames >= 4 and self.auto_end.isChecked():
            if quiet >= limit:
                self.finish_answer()
                return
            if quiet >= 1.0:
                self.status.setText(f"Your turn: answer out loud.   (ending in {max(1, round(limit - quiet))} s…)")
            else:
                self.status.setText(self.STATUS["listening"][0])
        elif self._speech_frames == 0 and now - self._listen_t0 > 20:
            self.status.setText("Your turn: answer out loud.   (no sound from your microphone yet: check it "
                                "above, or press Space when you have finished)")
        if now - self._listen_t0 > MAX_ANSWER_SECONDS:
            self.finish_answer()

    def finish_answer(self):
        if self.state != "listening":
            return
        self.clock.stop()
        self._answer_end = self._now()
        self._set_state("transcribing")
        self.recorder.stop()

    def repeat_question(self):
        if self.state != "listening" or not self._last_question:
            return
        self.clock.stop()
        self._discard = True
        self._set_state("speaking")
        self.recorder.stop()

    def _on_answer_recorded(self, ok: bool, error: str):
        if self._discard:
            self._discard = False
            if self.state == "speaking":
                self._answer_no -= 1
                self._speak_recruiter(self._last_question, record=False)
            return
        if self.state == "idle":
            return
        audio = self._answer_dir / "me.caf"
        if not audio.exists() or audio.stat().st_size < 4096:
            self._set_state("error", f"Your microphone could not be recorded. {error}".strip())
            self._pending_step = self._listen
            return
        self._transcribe(audio)

    def _transcribe(self, audio: Path):
        self._pending_step = lambda: self._transcribe(audio)
        self._set_state("transcribing")
        session = self.session
        lang = self.language.currentData()
        model = self.settings.get("whisper_model", "mlx-community/whisper-large-v3-turbo")

        def work():
            from ..transcribe import transcribe_answer
            return transcribe_answer(audio, lang, model)

        def ok(text):
            if session != self.session or self.state != "transcribing":
                return
            if not text:
                if self._end_after:
                    self._finish_session(early=True)
                    return
                self._speak_recruiter(SORRY[lang], record=False)
                return
            self.turns.append({"speaker": "me", "start": self._answer_start, "end": self._answer_end, "text": text})
            self._add_log("me", text)
            if self._end_after:
                self._finish_session(early=True)
            else:
                self._ask_recruiter()

        def err(msg):
            if session == self.session and self.state == "transcribing":
                if self._end_after:
                    self._finish_session(early=True)
                    return
                self._set_state("error", f"Your answer could not be transcribed: {msg}")

        run_task(work, ok, err, self)

    def _retry(self):
        if self.state == "error" and self._pending_step:
            self._pending_step()

    def end(self):
        """'End the interview' button: stops everything; the debrief is made if you answered at least once.
        An answer in progress is kept."""
        if self.state in ("listening", "transcribing"):
            self._end_after = True
            self.speaker.stop()
            if self.state == "listening":
                self.finish_answer()
            self.status.setText("Ending after this answer…")
            return
        self.session += 1  # ignore results still on their way
        self.clock.stop()
        self.speaker.stop()
        self._discard = True
        self.recorder.stop()
        self._finish_session(early=True)

    def _finish_session(self, early: bool = False):
        self._end_after = False
        answers = [t for t in self.turns if t["speaker"] == "me"]
        work_dir = self._work_dir
        self._work_dir = None
        self._set_state("idle")
        self.question.hide()
        if not answers:
            self.status.setText("Interview ended before any answer: nothing to analyse.")
            if work_dir:
                shutil.rmtree(work_dir, ignore_errors=True)
            return
        title = self.job_title.text().strip() or "Mock interview"
        iv = mock.save_session(title, self.job.toPlainText().strip(), self.language.currentData(), self.turns)
        if work_dir:
            if self.settings.get("delete_audio"):
                shutil.rmtree(work_dir, ignore_errors=True)
            else:
                shutil.move(str(work_dir), str(iv.folder / "answers"))
        self._saved_id = iv.id
        self.status.setText(("Interview ended. " if early else "Interview finished. ")
                            + f"{len(answers)} answers recorded. The debrief is being prepared…")
        self.result.setText("Analysis queued…")
        self.queue.submit(iv, self.settings, "analyse")
        self.interview_saved.emit(iv)
        self.status_message.emit("Mock interview saved; the report is being prepared.")

    # --- report ------------------------------------------------------------------------------------
    def _on_report_progress(self, interview_id: str, step: str, message: str):
        if interview_id == self._saved_id:
            self.result.setText(message)

    def _on_report_done(self, interview_id: str, report: str):
        if interview_id != self._saved_id:
            return
        meta = pipeline.Interview(paths.INTERVIEWS / interview_id).meta
        self._last_report = report
        self.result.setText(f"<b>Debrief ready: {meta.get('score')}/10</b> · {meta.get('questions', 0)} questions "
                            "(also in History)")
        self.open_btn.show()

    def _on_report_failed(self, interview_id: str, error: str):
        if interview_id == self._saved_id:
            self.result.setText(f"The debrief failed: {error[:200]} — retry it from the History tab "
                                "(Re-analyse).")

    @property
    def busy(self) -> bool:
        return self.state != "idle"

    def shutdown(self):
        self.session += 1
        self.speaker.stop()
        self._discard = True
        self.recorder.stop()
