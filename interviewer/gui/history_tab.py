"""All past interviews: open reports, retry, re-analyse, import an existing recording."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import pipeline
from .macos import open_file, reveal_in_finder

STATUS = {"recording": "Recording", "queued": "Waiting", "processing": "In progress", "done": "Done",
          "error": "Error"}
STEP = {"transcribe": "transcribing", "analyse": "analysing", "report": "writing report"}


class HistoryTab(QWidget):
    def __init__(self, settings: dict, queue, parent=None):
        super().__init__(parent)
        self.settings, self.queue = settings, queue
        root = QVBoxLayout(self)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Date", "Company", "Position", "Score", "Status"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.doubleClicked.connect(self.open_report)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        root.addWidget(self.table)

        row = QHBoxLayout()
        self.btn_open = QPushButton("Open report")
        self.btn_finder = QPushButton("Show in Finder")
        self.btn_reanalyse = QPushButton("Re-analyse")
        self.btn_retry = QPushButton("Redo from transcription")
        self.btn_delete = QPushButton("Delete")
        self.btn_import = QPushButton("Analyse a recording file…")
        self.btn_open.clicked.connect(self.open_report)
        self.btn_finder.clicked.connect(lambda: self._selected() and reveal_in_finder(
            self._selected().report_path or self._selected().folder))
        self.btn_reanalyse.setToolTip("Run the AI again on the existing transcript (e.g. after updating your profile)")
        self.btn_reanalyse.clicked.connect(lambda: self._resubmit("analyse"))
        self.btn_retry.clicked.connect(lambda: self._resubmit("transcribe"))
        self.btn_delete.clicked.connect(self.delete)
        self.btn_import.clicked.connect(self.import_file)
        for b in (self.btn_open, self.btn_finder, self.btn_reanalyse, self.btn_retry, self.btn_delete):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.btn_import)
        root.addLayout(row)
        self.refresh()

    def refresh(self):
        selected = self._selected().id if self._selected() else None
        self.interviews = pipeline.list_interviews()
        self.table.setRowCount(len(self.interviews))
        for r, iv in enumerate(self.interviews):
            m = iv.meta
            status = STATUS.get(m.get("status"), m.get("status", ""))
            if m.get("status") == "processing":
                status = f"In progress ({STEP.get(m.get('step'), '')})"
            if m.get("status") == "error":
                status = f"Error: {m.get('error', '')[:80]}"
            company = m.get("company") or m.get("context") or m.get("source_name", "")
            if m.get("mock"):
                company = "Mock interview" + (f" · {m['company']}" if m.get("company") else "")
            cells = [iv.created.strftime("%d/%m/%Y %H:%M"), company, m.get("job_title", ""),
                     f"{m['score']}/10" if m.get("score") is not None else "", status]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c == 3:
                    item.setTextAlignment(Qt.AlignCenter)
                if c == 4 and m.get("status") == "error":
                    item.setToolTip(m.get("error", ""))
                self.table.setItem(r, c, item)
            if iv.id == selected:
                self.table.selectRow(r)
        self._update_buttons()

    def _selected(self) -> pipeline.Interview | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return self.interviews[rows[0].row()] if rows and rows[0].row() < len(self.interviews) else None

    def _update_buttons(self):
        iv = self._selected()
        busy = bool(iv) and iv.meta.get("status") in ("recording", "queued", "processing")
        self.btn_open.setEnabled(bool(iv and iv.report_path))
        self.btn_finder.setEnabled(bool(iv))
        self.btn_reanalyse.setEnabled(bool(iv) and not busy and (iv.folder / "transcript.json").exists())
        self.btn_retry.setEnabled(bool(iv) and not busy and bool(iv.audio_files()))
        self.btn_delete.setEnabled(bool(iv) and not busy)

    def open_report(self, *_):
        iv = self._selected()
        if iv and iv.report_path:
            open_file(iv.report_path)

    def _resubmit(self, step: str):
        iv = self._selected()
        if iv:
            self.queue.submit(iv, self.settings, from_step=step)
            self.refresh()

    def delete(self):
        iv = self._selected()
        if iv and QMessageBox.question(
                self, "Delete interview", "Delete this interview (audio, transcript and report)?") == QMessageBox.Yes:
            pipeline.delete(iv)
            self.refresh()

    def import_file(self):
        file, _ = QFileDialog.getOpenFileName(
            self, "Choose an interview recording", str(Path.home()),
            "Audio / video (*.m4a *.mp3 *.wav *.caf *.mp4 *.mov *.aac *.ogg *.opus *.webm *.flac *.mkv)")
        if not file:
            return
        context, ok = QInputDialog.getText(self, "Interview context",
                                           "Company, position… (optional, helps the analysis):")
        if not ok:
            return
        iv = pipeline.import_recording(Path(file), context.strip(), self.settings.get("language", "auto"))
        self.queue.submit(iv, self.settings)
        self.refresh()
