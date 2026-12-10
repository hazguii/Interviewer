"""'My profile' (CV) and 'Legal documents' tabs: Claude reads your files and updates what the
app knows about you. Both texts stay editable by hand."""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QProgressBar, QPushButton, QSplitter, QTextBrowser, QPlainTextEdit, QVBoxLayout,
                               QWidget)
from PySide6.QtCore import Qt

from .. import knowledge, paths
from .macos import open_file
from .ui import theme
from .workers import run_task

DOC_FILTER = "Documents (*.pdf *.docx *.png *.jpg *.jpeg *.heic *.heif *.webp *.tif *.tiff *.txt *.md)"


def _editor() -> QPlainTextEdit:
    e = QPlainTextEdit()
    f = QFont("Menlo")
    f.setPointSize(12)
    e.setFont(f)
    return e


def _list_html(title: str, items: list[str], color: str = "#333") -> str:
    if not items:
        return ""
    lis = "".join(f"<li>{html.escape(i)}</li>" for i in items)
    return f"<p style='margin-bottom:2px'><b>{title}</b></p><ul style='color:{theme(color)}; margin-top:0'>{lis}</ul>"


class _KnowledgeTab(QWidget):
    file_path: Path
    busy_text = "The AI is reading your documents…"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.root = QVBoxLayout(self)
        self.buttons = QHBoxLayout()
        self.root.addLayout(self.buttons)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setFormat(self.busy_text)
        self.busy.setTextVisible(True)
        self.busy.hide()
        self.root.addWidget(self.busy)
        self.editor = _editor()
        self.editor.textChanged.connect(lambda: self.save_btn.setEnabled(True))
        self.feedback = QTextBrowser()
        self.feedback.setMaximumHeight(170)
        self.feedback.hide()
        self.save_btn = QPushButton("Save changes")
        self.save_btn.clicked.connect(self.save)
        self.revert_btn = QPushButton("Discard changes")
        self.revert_btn.clicked.connect(self.load)

    def load(self):
        paths.ensure_data()
        self.editor.blockSignals(True)
        self.editor.setPlainText(self.file_path.read_text("utf-8"))
        self.editor.blockSignals(False)
        self.save_btn.setEnabled(False)

    def save(self):
        self.file_path.write_text(self.editor.toPlainText(), "utf-8")
        self.save_btn.setEnabled(False)

    def _ask_save_first(self) -> bool:
        if self.save_btn.isEnabled():
            r = QMessageBox.question(self, "Unsaved changes", "Save your manual changes first?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel:
                return False
            if r == QMessageBox.Save:
                self.save()
        return True

    def _run(self, fn, on_result):
        self._set_busy(True)

        def ok(result):
            self._set_busy(False)
            self.load()
            on_result(result)

        def err(msg):
            self._set_busy(False)
            QMessageBox.warning(self, "Could not update", msg)

        run_task(fn, ok, err, self)

    def _set_busy(self, busy: bool):
        self.busy.setVisible(busy)
        for i in range(self.buttons.count()):
            w = self.buttons.itemAt(i).widget()
            if w:
                w.setEnabled(not busy)
        self.editor.setReadOnly(busy)


class ProfileTab(_KnowledgeTab):
    busy_text = "The AI is reading your CV and updating your profile…"

    def __init__(self, parent=None):
        self.file_path = paths.PROFILE
        super().__init__(parent)
        imp = QPushButton("Import my CV (PDF, Word, image)…")
        imp.clicked.connect(self.import_cv)
        self.buttons.addWidget(imp)
        self.buttons.addStretch(1)
        self.buttons.addWidget(self.revert_btn)
        self.buttons.addWidget(self.save_btn)
        intro = QLabel("This is what the app knows about you. The AI only uses these facts when it writes your "
                       "recommended answers, so keep it true and detailed. Import your CV to fill it in "
                       "automatically, then add details by hand (achievements with numbers, STAR stories…).")
        intro.setWordWrap(True)
        intro.setStyleSheet(theme("color:#555"))
        self.root.insertWidget(0, intro)
        self.root.addWidget(self.feedback)
        self.root.addWidget(self.editor, 1)
        self.load()

    def import_cv(self):
        if not self._ask_save_first():
            return
        files, _ = QFileDialog.getOpenFileNames(self, "Choose your CV", str(Path.home()), DOC_FILTER)
        if not files:
            return
        self._run(lambda: knowledge.update_profile([Path(f) for f in files]), self._show)

    def _show(self, result: dict):
        self.feedback.setHtml(_list_html("What changed", result.get("changes", []))
                              + _list_html("Worth adding to your profile", result.get("questions", []), "#1565c0"))
        self.feedback.show()


class LegalTab(_KnowledgeTab):
    busy_text = "The AI is reading your documents and updating your legal situation…"

    def __init__(self, parent=None):
        self.file_path = paths.LEGAL_SITUATION
        super().__init__(parent)
        add = QPushButton("Add documents (photos, scans, PDF)…")
        add.clicked.connect(self.add_documents)
        reread = QPushButton("Re-read all documents")
        reread.setToolTip("Rebuild the summary from every document (e.g. after deleting an old one)")
        reread.clicked.connect(lambda: self._ask_save_first() and self._run(
            lambda: knowledge.update_legal(reread_all=True), self._show))
        self.remove_btn = QPushButton("Remove selected document")
        self.remove_btn.clicked.connect(self.remove_document)
        for b in (add, reread, self.remove_btn):
            self.buttons.addWidget(b)
        self.buttons.addStretch(1)
        self.buttons.addWidget(self.revert_btn)
        self.buttons.addWidget(self.save_btn)

        intro = QLabel("Add your titre de séjour / VLS-TS, its validation, autorisation de travail, work contract, "
                       "ANEF receipts… The AI extracts the dates and conditions, keeps only the last characters "
                       "of document numbers, and uses this summary whenever an interview touches on your right to "
                       "work. The files stay in the app's data folder on your Mac.")
        intro.setWordWrap(True)
        intro.setStyleSheet(theme("color:#555"))
        self.root.insertWidget(0, intro)

        self.docs = QListWidget()
        self.docs.itemDoubleClicked.connect(lambda item: open_file(item.data(Qt.UserRole)))
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("Documents (double-click to open)"))
        ll.addWidget(self.docs)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.feedback)
        rl.addWidget(self.editor, 1)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([260, 700])
        self.root.addWidget(split, 1)
        self.load()

    def load(self):
        super().load()
        if hasattr(self, "docs"):
            self.docs.clear()
            for p in knowledge.list_documents("legal"):
                item = QListWidgetItem(p.name)
                item.setData(Qt.UserRole, str(p))
                self.docs.addItem(item)

    def add_documents(self):
        if not self._ask_save_first():
            return
        files, _ = QFileDialog.getOpenFileNames(self, "Choose your documents", str(Path.home()), DOC_FILTER)
        if files:
            self._run(lambda: knowledge.update_legal([Path(f) for f in files]), self._show)

    def remove_document(self):
        item = self.docs.currentItem()
        if item and QMessageBox.question(self, "Remove document",
                                         f"Delete {item.text()} from the app? (Then click “Re-read all "
                                         f"documents” to update the summary.)") == QMessageBox.Yes:
            Path(item.data(Qt.UserRole)).unlink(missing_ok=True)
            self.load()

    def _show(self, result: dict):
        self.feedback.setHtml(_list_html("⚠ To watch", result.get("warnings", []), "#c62828")
                              + _list_html("What changed", result.get("changes", [])))
        self.feedback.show()
