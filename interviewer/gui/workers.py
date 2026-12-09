"""Background work: the interview pipeline queue and one-off Claude tasks."""
from __future__ import annotations

import traceback
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from .. import pipeline


class _Signals(QObject):
    progress = Signal(str, str, str)   # interview id, step, message
    done = Signal(str, str)            # interview id, report path
    failed = Signal(str, str)          # interview id, error
    result = Signal(object)
    error = Signal(str)


class _PipelineJob(QRunnable):
    def __init__(self, iv: pipeline.Interview, settings: dict, from_step: str, signals: _Signals):
        super().__init__()
        self.iv, self.settings, self.from_step, self.signals = iv, settings, from_step, signals

    def run(self):
        try:
            out = pipeline.run(self.iv, self.settings,
                               lambda step, msg: self.signals.progress.emit(self.iv.id, step, msg),
                               from_step=self.from_step)
            self.signals.done.emit(self.iv.id, str(out))
        except Exception as e:
            self.signals.failed.emit(self.iv.id, str(e))


class PipelineQueue(QObject):
    """Interviews are processed one after another, so you can record the next interview while
    the previous one is still being analysed."""

    progress = Signal(str, str, str)
    done = Signal(str, str)
    failed = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.signals = _Signals()
        self.signals.progress.connect(self.progress)
        self.signals.done.connect(self.done)
        self.signals.failed.connect(self.failed)

    def submit(self, iv: pipeline.Interview, settings: dict, from_step: str = "transcribe"):
        iv.update(status="queued", error=None)
        self.pool.start(_PipelineJob(iv, dict(settings), from_step, self.signals))


class _Task(QRunnable):
    def __init__(self, fn: Callable, signals: _Signals):
        super().__init__()
        self.fn, self.signals = fn, signals

    def run(self):
        try:
            self.signals.result.emit(self.fn())
        except Exception as e:
            from ..claude_client import ClaudeError
            if not isinstance(e, ClaudeError):
                traceback.print_exc()
            self.signals.error.emit(str(e))


def run_task(fn: Callable, on_result: Callable, on_error: Callable, parent: QObject) -> None:
    """Run fn() in a background thread; callbacks run on the UI thread."""
    signals = _Signals(parent)
    signals.result.connect(on_result)
    signals.error.connect(on_error)
    QThreadPool.globalInstance().start(_Task(fn, signals))
