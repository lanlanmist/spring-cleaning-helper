# -*- coding: utf-8 -*-
"""日志模型（V4 S5.4）：日志的真相放在 Python，QML 只负责显示。

Tk 的日志是 Text 控件里的字，控件重建时用 `dump()` 抢救；QML 的日志页会被
Loader 销毁重建，控件里的字留不住。所以行存在这里：

- 页面加载时用 `lines` 一次性铺满（切页回来还在）；
- 此后靠 `appended` 逐行追加，行数超上限从头部整段裁掉。

上限与 `LogPanel.qml` 的 `maxLines` 默认值一致，两处不一致会让"切页前后
行数不同"，所以都用 800。

S21 起同一行还落一份到 `logs/run_YYYYmmdd_HHMMSS.log`（`path` 给定时）：
界面只留 800 行，文件写全量。起因是 2026-12-04 用户问「为什么只答了 10 题
就结束」，而日志只活在窗口里——关掉窗口后无据可查，只能抓屏。
"""

import os
import time

from PySide6.QtCore import Property, QObject, Signal, Slot

MAX_LINES = 800


def run_log_path(log_dir, now=None):
    """本次运行的日志文件：`<log_dir>/run_YYYYmmdd_HHMMSS.log`。

    同一秒里再起一个进程（重启、测试）不覆盖前一份：撞名就加 `_2`、`_3`。
    """
    stamp = time.strftime("%Y%m%d_%H%M%S", now or time.localtime())
    base = os.path.join(log_dir, "run_%s" % stamp)
    path = base + ".log"
    tail = 2
    while os.path.exists(path):
        path = "%s_%d.log" % (base, tail)
        tail += 1
    return path


class LogModel(QObject):
    """只增（有上限）的日志行。`append` 可从任意线程发信号，落库在调用线程。"""

    appended = Signal(str)
    cleared = Signal()
    countChanged = Signal()

    def __init__(self, max_lines=MAX_LINES, path=None, parent=None):
        super().__init__(parent)
        self._max = max(1, int(max_lines))
        self._lines = []
        self._file = None
        self._path = ""
        if path:
            self.attach_file(path)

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
        self._write_file(line)

    # ------------------------------------------------------------------
    # 落盘（S21）：界面 800 行封顶，文件写全量
    # ------------------------------------------------------------------
    def attach_file(self, path):
        """把日志同时写一份到文件；失败只影响落盘，界面照常。

        返回是否打开成功——调用方拿它在界面上记一条，别让用户以为
        “日志文件应该在 logs/ 里”。
        """
        self.close_file()
        try:
            folder = os.path.dirname(os.path.abspath(path))
            if folder and not os.path.isdir(folder):
                os.makedirs(folder)
            self._file = open(path, "a", encoding="utf-8", newline="\n")
            self._path = path
        except OSError:
            self._file = None
            self._path = ""
            return False
        return True

    def close_file(self):
        handle, self._file = self._file, None
        if handle is not None:
            try:
                handle.close()
            except OSError:
                pass

    def _write_file(self, line):
        handle = self._file
        if handle is None:
            return
        try:
            # 带时间戳：界面里只有部分行自带时间，文件要能独立对齐时序
            handle.write("%s | %s\n" % (time.strftime("%H:%M:%S"), line))
            handle.flush()          # 崩在最后一题也要留住
        except (OSError, ValueError):
            # 磁盘满 / 文件被删：停掉落盘，绝不因为日志把答题搞崩
            self.close_file()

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
