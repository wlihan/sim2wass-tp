"""可复用的界面控件。"""

from __future__ import annotations

import threading
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class TaskThread(QThread):
    """在后台线程里跑一个耗时函数，并把日志/结果/失败通过信号送回主线程。"""

    line = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[..., Any], parent=None):
        super().__init__(parent)
        self._fn = fn
        self._cancel = threading.Event()

    def run(self):
        try:
            result = self._fn(on_line=self.line.emit, cancel=self._cancel.is_set)
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001 —— 界面要展示任意异常
            self.failed.emit(f"{type(exc).__name__}: {exc}")

    def cancel(self):
        self._cancel.set()


class LogPane(QWidget):
    """只读日志 + 清空 / 保存。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setMaximumBlockCount(20000)

        self.clear_btn = QPushButton("清空")
        self.save_btn = QPushButton("保存日志")
        bar = QHBoxLayout()
        bar.addWidget(self.clear_btn)
        bar.addWidget(self.save_btn)
        bar.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.text)
        layout.addLayout(bar)

        self.clear_btn.clicked.connect(self.text.clear)
        self.save_btn.clicked.connect(self._save)

    def append(self, text: str):
        self.text.appendPlainText(text)

    def _save(self):
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getSaveFileName(self, "保存日志", "run.log", "文本 (*.log *.txt)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.text.toPlainText())
