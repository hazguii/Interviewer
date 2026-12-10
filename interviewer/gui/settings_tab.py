from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

from .. import __version__, paths
from .. import claude_client, gemini_client
from ..llm import PROVIDERS, check_connection, provider
from .macos import open_file
from .ui import grow_form, theme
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

        # AI provider ---------------------------------------------------------------------
        box = QGroupBox("AI service")
        form = grow_form(QFormLayout(box))
        self.provider = QComboBox()
        for value, label in PROVIDERS.items():
            self.provider.addItem(label, value)
        self.provider.setCurrentIndex(max(0, self.provider.findData(provider(settings))))
        self.provider.currentIndexChanged.connect(self._provider_changed)
        form.addRow("Use", self.provider)

        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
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
        form.addRow("API key", self.key)
        form.addRow("", row)

        self.gemini_model = QComboBox()
        self.gemini_model.setEditable(True)
        self.gemini_model.addItem("auto")
        current = settings.get("gemini_model", "auto")
        if current != "auto":
            self.gemini_model.addItem(current)
        self.gemini_model.setCurrentText(current)
        self.gemini_model.setToolTip("'auto' picks the newest stable Gemini Pro model your key can use.")
        self.gemini_model.currentTextChanged.connect(self._save)
        self.gemini_model_label = QLabel("Gemini model")
        form.addRow(self.gemini_model_label, self.gemini_model)

        self.status = QLabel()
        self.status.setWordWrap(True)
        form.addRow("Status", self.status)
        self.help = QLabel()
        self.help.setOpenExternalLinks(True)
        self.help.setWordWrap(True)
        self.help.setStyleSheet(theme("color:#555"))
        form.addRow("", self.help)
        root.addWidget(box)
        self._refresh_provider_ui()

        # Behaviour -------------------------------------------------------------------------
        box2 = QGroupBox("Behaviour")
        f2 = grow_form(QFormLayout(box2))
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
            "import them) are sent to the AI service chosen above (Claude or Gemini).\n"
            "• Recording someone without telling them may be illegal where you or they are: tell the recruiter "
            "or ask for consent.")
        info.setWordWrap(True)
        info.setStyleSheet(theme("color:#444"))
        l3.addWidget(info)
        data_btn = QPushButton("Open the data folder")
        data_btn.clicked.connect(lambda: open_file(paths.DATA))
        l3.addWidget(data_btn)
        root.addWidget(box3)

        root.addStretch(1)
        version = QLabel(f"Interviewer v{__version__}")
        version.setStyleSheet(theme("color:#888"))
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
        s["ai_provider"] = self.provider.currentData()
        s["gemini_model"] = self.gemini_model.currentText().strip() or "auto"
        paths.save_settings(s)
        if hide_before != s["hide_from_screen_sharing"]:
            self.hide_changed.emit(s["hide_from_screen_sharing"])

    def _module(self):
        return gemini_client if self.provider.currentData() == "gemini" else claude_client

    def _refresh_provider_ui(self):
        gemini = self.provider.currentData() == "gemini"
        self.gemini_model.setVisible(gemini)
        self.gemini_model_label.setVisible(gemini)
        saved = self._module().get_saved_key()
        if saved:
            self.key.setPlaceholderText("A key is saved. Paste a new one to replace it.")
        else:
            self.key.setPlaceholderText(("AIza…" if gemini else "sk-ant-…") + "  (saved in your macOS Keychain)")
        if gemini:
            self.help.setText(
                "Create a key at <a href='https://aistudio.google.com/apikey'>aistudio.google.com</a>. "
                "Note: on Google's free tier, Google may use what you send (transcripts, CV, documents) "
                "to improve its products; the paid tier does not. Check Google's current terms.")
        else:
            self.help.setText(
                "Create a key at <a href='https://platform.claude.com/settings/keys'>platform.claude.com</a> "
                "(Claude Console account, billed per use: a few tens of cents per interview). "
                "If you signed in with <code>ant auth login</code>, no key is needed.")

    def _provider_changed(self):
        self._save()
        self._refresh_provider_ui()
        self.test()

    def _save_key(self):
        key = self.key.text().strip()
        if not key:
            return
        try:
            where = self._module().save_key(key)
        except Exception as e:
            self.status.setText(f"✕ Could not save the key: {e}")
            self.status.setStyleSheet(theme("color:#c62828"))
            return
        self.key.clear()
        self._refresh_provider_ui()
        if where != "Keychain":
            self.key.setPlaceholderText("A key is saved (private file in the data folder). Paste a new one to replace it.")
        self.test()

    def _remove_key(self):
        try:
            self._module().save_key(None)
        except Exception as e:
            self.status.setText(f"✕ Could not remove the key: {e}")
            self.status.setStyleSheet(theme("color:#c62828"))
            return
        self._refresh_provider_ui()
        self.test()

    def _load_gemini_models(self):
        def ok(models):
            current = self.gemini_model.currentText()
            self.gemini_model.blockSignals(True)
            self.gemini_model.clear()
            self.gemini_model.addItems(["auto"] + models)
            self.gemini_model.setCurrentText(current)
            self.gemini_model.blockSignals(False)
        run_task(gemini_client.available_models, ok, lambda _msg: None, self)

    def test(self, silent: bool = False):
        self.status.setText("Checking…")
        self.status.setStyleSheet(theme("color:#555"))

        def ok(msg):
            self.status.setText("✓ " + msg)
            self.status.setStyleSheet(theme("color:#2e7d32"))
            if self.provider.currentData() == "gemini":
                self._load_gemini_models()

        def err(msg):
            self.status.setText("✕ " + msg)
            self.status.setStyleSheet(theme("color:#c62828"))

        run_task(check_connection, ok, err, self)
