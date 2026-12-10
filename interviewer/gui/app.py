"""Interviewer desktop app."""
from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QTabWidget

from .. import __version__, paths, pipeline
from . import macos


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        from .history_tab import HistoryTab
        from .interview_tab import InterviewTab
        from .knowledge_tabs import LegalTab, ProfileTab
        from .mock_tab import MockTab
        from .settings_tab import SettingsTab
        from .workers import PipelineQueue

        self.settings = paths.load_settings()
        self.setWindowTitle("Interviewer")
        self.resize(940, 900)

        self.queue = PipelineQueue(self)
        self.tabs = QTabWidget()
        self.interview = InterviewTab(self.settings, self.queue)
        self.mock = MockTab(self.settings, self.queue, self.interview.watcher.changed)
        self.interview.other_busy = lambda: self.mock.busy
        self.mock.other_busy = lambda: self.interview.recorder.running
        self.history = HistoryTab(self.settings, self.queue)
        self.profile = ProfileTab()
        self.legal = LegalTab()
        self.settings_tab = SettingsTab(self.settings)
        self.tabs.addTab(self.interview, "Interview")
        self.tabs.addTab(self.mock, "Mock interview")
        self.tabs.addTab(self.history, "History")
        self.tabs.addTab(self.profile, "My profile")
        self.tabs.addTab(self.legal, "Legal documents")
        self.tabs.addTab(self.settings_tab, "Settings")
        self.setCentralWidget(self.tabs)
        self.statusBar().showMessage(f"Interviewer v{__version__}")

        self.interview.recording_finished.connect(lambda _: self.history.refresh())
        self.interview.status_message.connect(lambda m: self.statusBar().showMessage(m, 5000))
        self.mock.interview_saved.connect(lambda _: self.history.refresh())
        self.mock.status_message.connect(lambda m: self.statusBar().showMessage(m, 5000))
        self.queue.progress.connect(self.interview.on_progress)
        self.queue.progress.connect(lambda *_: self.history.refresh())
        self.queue.done.connect(self.interview.on_done)
        self.queue.done.connect(self._on_done)
        self.queue.failed.connect(self.interview.on_failed)
        self.queue.failed.connect(self._on_failed)
        self.settings_tab.hide_changed.connect(self._apply_hide)
        self.tabs.currentChanged.connect(lambda i: self.tabs.widget(i) is self.history and self.history.refresh())

        self._resume_unfinished()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, lambda: self._apply_hide(self.settings.get("hide_from_screen_sharing", True)))

    def _apply_hide(self, hidden: bool):
        macos.hide_from_screen_capture(self, hidden)

    def _resume_unfinished(self):
        """Interviews that were recorded or being processed when the app closed are finished now."""
        for iv in pipeline.list_interviews():
            status = iv.meta.get("status")
            if status in ("queued", "processing") or (status == "recording" and iv.audio_files()):
                self.queue.submit(iv, self.settings)
            elif status == "recording":
                iv.update(status="error", error="The app was closed before anything was recorded.")
        self.history.refresh()

    def _on_done(self, interview_id: str, report: str):
        iv = pipeline.Interview(paths.INTERVIEWS / interview_id)
        meta = iv.meta
        what = " – ".join(x for x in (meta.get("company"), meta.get("job_title")) if x) or "Interview"
        macos.notify("Interview report ready", f"{what}: {meta.get('score')}/10")
        if self.settings.get("open_report", True):
            macos.open_file(report)
        self.history.refresh()

    def _on_failed(self, interview_id: str, error: str):
        macos.notify("Interview analysis failed", error[:120])
        self.history.refresh()

    def closeEvent(self, event):
        if self.interview.recorder.running:
            r = QMessageBox.question(self, "Recording in progress",
                                     "An interview is being recorded. Stop it and quit? "
                                     "It will be analysed next time you open the app.")
            if r != QMessageBox.Yes:
                event.ignore()
                return
        if self.mock.busy:
            r = QMessageBox.question(self, "Mock interview in progress",
                                     "A mock interview is running. Quit anyway? It will not be analysed.")
            if r != QMessageBox.Yes:
                event.ignore()
                return
        if self.queue.pool.activeThreadCount():
            r = QMessageBox.question(self, "Analysis in progress",
                                     "An interview is still being processed. Quit anyway? "
                                     "It will resume next time you open the app.")
            if r != QMessageBox.Yes:
                event.ignore()
                return
        self.mock.shutdown()
        self.interview.shutdown()
        event.accept()


def main():
    macos.set_app_name("Interviewer")
    app = QApplication(sys.argv)
    app.setApplicationName("Interviewer")
    app.setApplicationVersion(__version__)
    icon = paths.ROOT / "assets" / "icon.png"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    try:
        paths.helper_binary()
    except FileNotFoundError as e:
        QMessageBox.critical(None, "Interviewer", str(e))
        return 1
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
