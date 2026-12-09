from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

from .. import __version__, paths
from ..claude_client import check_connection, get_saved_key, save_key
from .macos import open_file
from .workers import run_task

WHISPER_MODELS = [
    ("Fast and accurate (recommended)", "mlx-community/whisper-large-v3-turbo"),
    ("Most accurate (slower)", "mlx-community/whisper-large-v3-mlx"),
    ("Fastest (less accurate)", "mlx-community/whisper-small-mlx"),
]


class SettingsTab(QWidget):
    hide_changed = Signal(bool)

    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.settings = settings
        root = QVBoxLayout(self)

        # Claude ------------------------------------------------------------------------
        box = QGroupBox("Claude API")
        form = QFormLayout(box)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("sk-ant-…  (saved in your macOS Keychain)")
        if get_saved_key():
            self.key.setPlaceholderText("A key is saved in your Keychain. Paste a new one to replace it.")
        row = QHBoxLayout()
        save = QPushButton("Save key")
        save.clicked.connect(self._save_key)
        remove = QPushButton("Remove key")
        remove.clicked.connect(self._remove_key)
        test = QPushButton("Test connection")
        test.clicked.connect(self.test)
        for b in (save, remove, test):
            row.addWidget(b)
        row.addStretch(1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        form.addRow("API key", self.key)
        form.addRow("", row)
        form.addRow("Status", self.status)
        help_ = QLabel("Create a key at <a href='https://platform.claude.com/settings/keys'>platform.claude.com</a> "
                       "(Claude Console account, billed per use: a few tens of cents per interview). "
                       "If you signed in with <code>ant auth login</code>, no key is needed.")
        help_.setOpenExternalLinks(True)
        help_.setWordWrap(True)
        help_.setStyleSheet("color:#555")
        form.addRow("", help_)
        root.addWidget(box)

        # Behaviour -------------------------------------------------------------------------
        box2 = QGroupBox("Behaviour")
        f2 = QFormLayout(box2)
        auto = QHBoxLayout()
        self.auto_stop = QCheckBox("Stop recording automatically after")
        self.auto_stop.setChecked(settings.get("auto_stop", True))
        self.auto_minutes = QSpinBox()
        self.auto_minutes.setRange(1, 30)
        self.auto_minutes.setValue(int(settings.get("auto_stop_minutes", 2)))
        self.auto_minutes.setSuffix(" min of silence")
        auto.addWidget(self.auto_stop)
        auto.addWidget(self.auto_minutes)
        auto.addStretch(1)
        f2.addRow(auto)
        self.open_report = QCheckBox("Open the report automatically when it is ready")
        self.open_report.setChecked(settings.get("open_report", True))
        self.delete_audio = QCheckBox("Delete the audio once the report is done (keeps the transcript)")
        self.delete_audio.setChecked(settings.get("delete_audio", False))
        self.hide = QCheckBox("Hide this window from screen sharing and screenshots")
        self.hide.setChecked(settings.get("hide_from_screen_sharing", True))
        for w in (self.open_report, self.delete_audio, self.hide):
            f2.addRow(w)
        self.model = QComboBox()
        for label, value in WHISPER_MODELS:
            self.model.addItem(label, value)
        self.model.setCurrentIndex(max(0, self.model.findData(settings.get("whisper_model"))))
        f2.addRow("Transcription", self.model)
        for w in (self.auto_stop, self.open_report, self.delete_audio, self.hide):
            w.toggled.connect(self._save)
        self.auto_minutes.valueChanged.connect(self._save)
        self.model.currentIndexChanged.connect(self._save)
        root.addWidget(box2)

        # Privacy -------------------------------------------------------------------------
        box3 = QGroupBox("Privacy")
        l3 = QVBoxLayout(box3)
        info = QLabel(
            "• Teams, WhatsApp, Meet and Zoom are not notified: the app reads your microphone (macOS lets several "
            "apps share it) and captures the sound through a private macOS audio tap, which creates no device "
            "they can see. macOS still shows its own microphone indicator in your menu bar, visible only to you.\n"
            "• Screen sharing: with the option above, most screen-sharing apps show an empty area instead of this "
            "window. To be safe, share only the call window or a document, not your whole screen.\n"
            "• Transcription runs on your Mac. Only the text transcript, your profile and your documents (when you "
            "import them) are sent to the Claude API.\n"
            "• Recording someone without telling them may be illegal where you or they are: tell the recruiter "
            "or ask for consent.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#444")
        l3.addWidget(info)
        data_btn = QPushButton("Open the data folder")
        data_btn.clicked.connect(lambda: open_file(paths.DATA))
        l3.addWidget(data_btn)
        root.addWidget(box3)

        root.addStretch(1)
        version = QLabel(f"Interviewer v{__version__}")
        version.setStyleSheet("color:#888")
        root.addWidget(version)
        self.test(silent=True)

    def _save(self):
        s = self.settings
        s["auto_stop"] = self.auto_stop.isChecked()
        s["auto_stop_minutes"] = self.auto_minutes.value()
        s["open_report"] = self.open_report.isChecked()
        s["delete_audio"] = self.delete_audio.isChecked()
        hide_before = s.get("hide_from_screen_sharing", True)
        s["hide_from_screen_sharing"] = self.hide.isChecked()
        s["whisper_model"] = self.model.currentData()
        paths.save_settings(s)
        if hide_before != s["hide_from_screen_sharing"]:
            self.hide_changed.emit(s["hide_from_screen_sharing"])

    def _save_key(self):
        key = self.key.text().strip()
        if not key:
            return
        save_key(key)
        self.key.clear()
        self.key.setPlaceholderText("A key is saved in your Keychain. Paste a new one to replace it.")
        self.test()

    def _remove_key(self):
        save_key(None)
        self.key.setPlaceholderText("sk-ant-…  (saved in your macOS Keychain)")
        self.test()

    def test(self, silent: bool = False):
        self.status.setText("Checking…")
        self.status.setStyleSheet("color:#555")

        def ok(msg):
            self.status.setText("✓ " + msg)
            self.status.setStyleSheet("color:#2e7d32")

        def err(msg):
            self.status.setText("✕ " + msg)
            self.status.setStyleSheet("color:#c62828")

        run_task(check_connection, ok, err, self)
