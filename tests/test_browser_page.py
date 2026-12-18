# -*- coding: utf-8 -*-
"""AI 网页页（V4 S6b）端到端：真的起 WebEngine，把 JS 通道走通。

本进程只负责拉起子进程（`tests/browser_page_child.py`）并看结果：
`QtWebEngineQuick.initialize()` 必须在 `QGuiApplication` 之前，而这里
早就有 app 了（其它 Qt 测试建过），同进程再 initialize 是未定义行为。

子进程里验证的七件事（少一件就说明外壳没接对）：
  1. `browserLoader` 首次切到 AI 页才编译（`active` 由 `browserOpened` 驱动）；
  2. `WebEngineProfile` 的落盘路径确实来自 `browserProfilePath`，并真的
     生成了 Cookies 等文件（重启免登录的基础）；
  3. `probe()` 能读到页面上的最后一条助手消息；
  4. `send_text()` 点中了发送键（返回 "clicked"），且输入框真的被清空
     （未登录的站点点了不清空，靠这一条才能不白等）；
  5. `read_reply()` 与 probe 文本一致；
  6. `setHidden(True)` 之后仍能读到文本（“隐藏只是不显示，页面仍活着”）。
"""

import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHILD = os.path.join(ROOT, "tests", "browser_page_child.py")

try:
    import PySide6.QtWebEngineQuick        # noqa: F401 —— 只探可用性
    HAVE_WEBENGINE = True
except ImportError:                        # pragma: no cover - 精简发行版
    HAVE_WEBENGINE = False


def _result_line(text):
    """从子进程输出里取 `RESULT {json}` 那一行。"""
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("RESULT "):
            try:
                return json.loads(line[len("RESULT "):])
            except ValueError:
                return None
    return None


@unittest.skipUnless(HAVE_WEBENGINE, "未安装 QtWebEngine")
class BrowserPageEndToEndTest(unittest.TestCase):
    def test_page_and_js_channel(self):
        proc = subprocess.run(
            [sys.executable, "-u", CHILD],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=240,
            env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        out = proc.stdout.decode("utf-8", "replace")
        err = proc.stderr.decode("utf-8", "replace")
        payload = _result_line(out)

        self.assertIsNotNone(
            payload,
            "子进程没有输出 RESULT 行（返回码 %d）\n--- stdout ---\n%s\n"
            "--- stderr ---\n%s" % (proc.returncode, out[-4000:], err[-4000:]))
        self.assertEqual(proc.returncode, 0,
                         "checks=%r\n--- stderr ---\n%s"
                         % (payload.get("checks"), err[-4000:]))
        self.assertTrue(payload.get("pass"), payload.get("checks"))

        checks = payload["checks"]
        for name in ("view_found", "adapted_chip", "other_chip", "loaded",
                     "probe_text", "send_clicked", "input_cleared",
                     "read_text", "hidden_still_reads", "profile_files",
                     "no_qml_warnings"):
            self.assertTrue(checks[name], name)

        # 登录态落在注入的路径下，而且真的写出了 cookie 库
        self.assertTrue(payload["profile"]["dir"].endswith("webprofile"))
        self.assertIn("Cookies", " ".join(payload["profile"]["sample"]))

        # 首次编译 AI 页的代价留个数（本机 offscreen 实测 ~1.2s）
        marks = dict(payload["marks"])
        self.assertIn("compile_ms", marks)
        self.assertLess(marks["total_ms"], 60000, "端到端超时")


if __name__ == "__main__":
    unittest.main()
