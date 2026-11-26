# -*- coding: utf-8 -*-
"""日志模型（V4 S5.4）：日志的真相放在 Python，QML 只负责显示。

Tk 的日志是 Text 控件里的字，控件重建时用 `dump()` 抢救；QML 的日志页会被
Loader 销毁重建，控件里的字留不住。所以行存在这里：

- 页面加载时用 `lines` 一次性铺满（切页回来还在）；
- 此后靠 `appended` 逐行追加，行数超上限从头部整段裁掉。

上限与 `LogPanel.qml` 的 `maxLines` 默认值一致，两处不一致会让"切页前后
行数不同"，所以都用 800。
"""

from PySide6.QtCore import Property, QObject, Signal, Slot

MAX_LINES = 800


class LogModel(QObject):
    """只增（有上限）的日志行。`append` 可从任意线程发信号，落库在调用线程。"""

    appended = Signal(str)
    cleared = Signal()
    countChanged = Signal()

    def __init__(self, max_lines=MAX_LINES, parent=None):
        super().__init__(parent)
        self._max = max(1, int(max_lines))
        self._lines = []

    # ------------------------------------------------------------------
    def _get_count(self):
        return len(self._lines)

    count = Property(int, _get_count, notify=countChanged)

    def _get_max(self):
        return self._max

    maxLines = Property(int, _get_max, constant=True)      # 给日志页显示“最多 N 行”

    def _get_lines(self):
        return list(self._lines)

    lines = Property(list, _get_lines, notify=countChanged)

    @Slot(str)
    def append(self, text):
        line = "" if text is None else str(text)
        self._lines.append(line)
        extra = len(self._lines) - self._max
        if extra > 0:
            del self._lines[:extra]
        self.countChanged.emit()
        self.appended.emit(line)

    @Slot()
    def clear(self):
        if not self._lines:
            return
        self._lines = []
        self.countChanged.emit()
        self.cleared.emit()

    @Slot(result=str)
    def dump(self):
        return "\n".join(self._lines)
