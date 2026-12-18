# -*- coding: utf-8 -*-
"""S6b 端到端自检的子进程（不是测试模块，由 tests/test_browser_page.py 拉起）。

必须在**独立进程**里跑：`QtWebEngineQuick.initialize()` 要求早于
`QGuiApplication`，而 unittest 进程里 app 早就在了（同一个进程里再 initialize
是未定义行为）。

路径：本地 http 起一个固定页面（`data:` 会被 `sites.py` 的 http(s) 校验挡掉，
顺带也验证了那层校验），用假站点适配器把四条通路走一遍：
probe / send / read / **隐藏后仍可读**。不联网、不登录、不碰用户的
%LOCALAPPDATA%（登录态落到临时目录）。

输出一行以 `RESULT ` 开头的 JSON；进程返回码 0 表示全部通过。
"""

import http.server
import json
import os
import sys
import tempfile
import threading
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS",
                      "--disable-gpu --no-sandbox --disable-dev-shm-usage")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# 登录态写到临时目录，别碰用户真正的 %LOCALAPPDATA%\CleanHelper
TMP = tempfile.mkdtemp(prefix="cleanhelper-s6b-")
os.environ["LOCALAPPDATA"] = TMP
os.environ["APPDATA"] = TMP

from PySide6.QtWebEngineQuick import QtWebEngineQuick          # noqa: E402

QtWebEngineQuick.initialize()

from PySide6.QtCore import (QMetaObject, QObject, QTimer, QUrl,  # noqa: E402
                            Qt)
from PySide6.QtGui import QGuiApplication                      # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine                # noqa: E402
from PySide6.QtQuick import QQuickItem                         # noqa: E402

import ui.app as qt_app                                        # noqa: E402
from core.answer import pagejs                                  # noqa: E402
from ui.browser import profile_paths                            # noqa: E402

# 假页面要像真站点一样“点发送就把输入框收走”：`send_text` 现在靠这个
# 判定“真的发出去了”（未登录的 Kimi 点了也不清空，回值却是 clicked）。
HTML = ("<html><body>"
        "<div id='a'>最终答案：B</div>"
        "<textarea id='q'></textarea>"
        "<button id='send'>发送</button>"
        "<script>"
        "document.getElementById('send').addEventListener('click',function(){"
        "var q=document.getElementById('q');"
        "if(!q.value.trim())return;"
        "document.getElementById('a').textContent='最终答案：B';"
        "q.value='';"
        "});"
        "</script>"
        "</body></html>")

SITE = {
    "id": "probe", "name": "自检页",
    "url": "",                       # main() 里换成临时服务地址
    "input": "textarea#q", "send": "button#send",
    "assistant": "#a", "stop": "#stop",
}


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):                # 别往控制台刷访问日志
        pass


def _serve():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, "http://127.0.0.1:%d/fake.html" % server.server_address[1]


def _walk_items(item, found):
    """按可视树收集（`childItems()`），并按下标遍历查 objectName。

    不能用 `findChildren(QObject, ...)`：Repeater 孵出来的委托只设了
    parentItem，QObject 父对象是 None（`tests/test_qt_pages.py` 里记过
    同一条坑），走 QObject 树会整批漏掉。
    """
    if item is None:
        return found
    found.append(item)
    for child in item.childItems():
        _walk_items(child, found)
    return found


def _find_by_name(root, name):
    for item in _walk_items(root, []):
        if item.objectName() == name:
            return item
    return None


def main():
    server, site_url = _serve()
    params = os.path.join(TMP, "params.json")
    with open(params, "w", encoding="utf-8") as f:
        # 两个站：`probe` 未适配、`deepseek` 已适配（标记由 id 推出来），
        # 用来验证 AI 页那两行按钮的文案（S16）。
        json.dump({"ai_site": "probe",
                   "ai_sites": [dict(SITE, url=site_url),
                                dict(SITE, id="deepseek",
                                     name="DeepSeek（自检）", url=site_url)],
                   "browser_hidden_during_run": True},
                  f, ensure_ascii=False)

    app = QGuiApplication([])
    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda errs: warnings.extend(e.toString() for e in errs))
    models = qt_app.bind_models(engine, params, threaded=False, log_dir="")
    engine.load(QUrl.fromLocalFile(os.path.join(qt_app._qml_dir(), qt_app.QML_MAIN)))
    roots = engine.rootObjects()
    if not roots:
        print("RESULT " + json.dumps({"pass": False, "fatal": "Main.qml 未载入",
                                      "warnings": warnings}, ensure_ascii=False))
        return 1
    win = roots[0]

    result = {"warnings": warnings, "marks": []}
    t0 = time.perf_counter()

    def pump_until(predicate, timeout_s):
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            app.processEvents()
            if predicate():
                return True
            time.sleep(0.02)
        return False

    win.setProperty("currentPage", "browser")

    # 1) 首次点 AI 页 → browserLoader 编译 → item 出现
    loader = win.findChild(QObject, "browserLoader")
    ok = pump_until(lambda: loader is not None
                    and loader.property("item") is not None, 30)
    result["marks"].append(["compile_ms",
                            round((time.perf_counter() - t0) * 1000, 1)])
    result["loader_compiled"] = bool(ok)
    result["active"] = bool(loader.property("active")) if loader else None
    if not ok:
        print("RESULT " + json.dumps(result, ensure_ascii=False))
        return 1

    page = loader.property("item")
    view = page.findChild(QObject, "browserView")
    result["view_found"] = view is not None
    result["profile_property"] = page.property("profileRoot")

    # 1b) 站点按钮分两行：已适配 / 未适配（S16）。文案里带标记，
    #     用户点之前就知道哪个站真机走通过。
    pump_until(lambda: _find_by_name(page, "siteChipLabel_deepseek")
               is not None
               and _find_by_name(page, "siteChipLabel_probe") is not None,
               10)
    adapted_chip = _find_by_name(page, "siteChipLabel_deepseek")
    other_chip = _find_by_name(page, "siteChipLabel_probe")
    result["adapted_chip"] = (adapted_chip.property("text")
                              if adapted_chip is not None else None)
    result["other_chip"] = (other_chip.property("text")
                            if other_chip is not None else None)
    # 诊断用：模型侧给了什么、两行各建了几个 delegate
    result["sites"] = models.browser.sites
    adapted_rep = page.findChild(QObject, "adaptedSitesRepeater")
    other_rep = page.findChild(QObject, "otherSitesRepeater")
    result["adapted_count"] = (adapted_rep.property("count")
                               if adapted_rep is not None else None)
    result["other_count"] = (other_rep.property("count")
                             if other_rep is not None else None)

    # 2) 等页面载入（status 由 BrowserModel 在看 loadStateChanged 后改写）
    loaded = pump_until(lambda: "已载入" in models.browser.status, 30)
    result["marks"].append(["loaded_ms",
                            round((time.perf_counter() - t0) * 1000, 1)])
    result["status_after_load"] = models.browser.status
    result["loaded"] = bool(loaded)

    # 3) 工作线程跑 JS（GUI 线程同步调用会死锁，BrowserModel 会直接报错）
    state = {}

    def worker():
        browser = models.browser
        try:
            probe = browser.probe()
            state["probe"] = [probe.has_stop, probe.send_enabled, probe.text]
            state["send"] = browser.send_text("hello")
            state["input_after"] = browser.call(
                pagejs.input_text_js(browser.site()))
            state["read"] = browser.read_reply()
            browser.setHidden(True)
            hidden = browser.probe()
            state["probe_hidden"] = [hidden.has_stop, hidden.send_enabled,
                                     hidden.text]
            state["hidden_flag"] = browser.hidden
            browser.setHidden(False)
        except Exception as e:                   # noqa: BLE001
            state["error"] = "%s: %s" % (type(e).__name__, e)
        finally:
            # 跨线程退出：排队一条 queued 调用，别直接调 app.quit()
            QMetaObject.invokeMethod(app, "quit", Qt.QueuedConnection)

    threading.Thread(target=worker, name="probe-js", daemon=True).start()
    QTimer.singleShot(60000, app.quit)
    app.exec()

    result["js"] = state
    result["marks"].append(["total_ms",
                            round((time.perf_counter() - t0) * 1000, 1)])

    prof, cache = profile_paths()
    files = []
    for base, _dirs, names in os.walk(prof):
        for name in names:
            files.append(os.path.relpath(os.path.join(base, name), prof))
    result["profile"] = {"dir": prof, "files": len(files),
                         "sample": sorted(files)[:6]}
    result["cache_dir"] = cache
    server.shutdown()

    checks = {
        "view_found": result["view_found"],
        # 已适配的站排第一行、文案带“已适配”；其余站另起一行标“未适配”
        "adapted_chip": result["adapted_chip"] == "已适配 DeepSeek（自检）",
        "other_chip": result["other_chip"] == "未适配 自检页",
        "loaded": result["loaded"],
        "probe_text": state.get("probe", [None, None, None])[2] == "最终答案：B",
        "probe_send_enabled": state.get("probe", [None, False])[1] is True,
        "send_clicked": state.get("send") == "clicked",
        "input_cleared": state.get("input_after") == "",
        "read_text": state.get("read") == "最终答案：B",
        "hidden_still_reads": state.get("probe_hidden", [None, None, None])[2]
                              == "最终答案：B",
        "hidden_flag": state.get("hidden_flag") is True,
        "profile_files": result["profile"]["files"] > 0,
        "no_qml_warnings": not warnings,
    }
    result["checks"] = checks
    result["pass"] = all(checks.values())
    print("RESULT " + json.dumps(result, ensure_ascii=False))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
