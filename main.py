# -*- coding: utf-8 -*-
"""程序入口（V4 S5.5b 起）。

只剩一件事：把 Qt 外壳跑起来。Tk 过渡外壳与它的九个模块已在 S5.5b 删除，
`--qt` 开关保留为兼容参数——旧快捷方式带着它启动也不会报错。

依赖缺失时给一条可执行的提示，而不是抛 ImportError 后一闪而过。

S6b-6 起第一件事是 `_prepare_console()`：不切代码页的话，终端里的中文会
变成 `鐔勫睆` 这种“UTF-8 字节被按 GBK 读”的乱码。
"""

import os
import sys


def _prepare_console():
    """把 Windows 控制台与两个流统一到 UTF-8。

    `chcp 65001` 只作用于敲命令的那个窗口，程序自己切才在双击启动、
    从别的程序拉起时同样生效；`reconfigure` 管的是 Python 这一侧。
    没有控制台（pythonw）时静默跳过。
    """
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleOutputCP(65001)
            kernel32.SetConsoleCP(65001)
        except Exception:                       # noqa: BLE001 —— 无控制台
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                       # noqa: BLE001 —— 已被换过的流
            pass


def _self_check_app_name(adb):
    """S14：读一遍 App 的显示名，顺带验证“资源表那条链”在冻结环境里也通。

    读不到不算失败（日志会退回只念包名）；包名取 `params.json` 里配的那个，
    没有就回 `sm.DEFAULT_PACKAGE`——与起跑日志同一条口径。
    """
    import io
    import json

    import config
    from core import appname
    from core import supermode as sm

    package = sm.DEFAULT_PACKAGE
    try:
        with io.open(config.PARAMS_FILE, encoding="utf-8") as handle:
            section = (json.load(handle) or {}).get("supermode") or {}
        package = sm.normalize_config(section)["package"]
    except Exception:                           # noqa: BLE001 —— 没参数文件就用默认包名
        pass
    return package, appname.label_of(adb, package)


def self_check():
    """打包版环境自检（无界面）：adb / OCR 模型 / 内置浏览器三项。

    发版冒烟拿它当闸门——`大扫除小助手.exe --self-check` 退出码 0 才算这三样
    在冻结环境里真的能用（模型确实从 exe 同级 `models/rapid` 读到了）；
    用户机器上出问题，也先跑它把环境因素排除掉。
    """
    import time

    import config

    problems = []
    print("[自检] 程序目录：%s" % config.BASE_DIR)
    print("[自检] 版本：%s" % config.APP_VERSION)

    try:
        from adb_service import AdbService
        adb = AdbService()
        first = adb._run(["version"]).strip().splitlines()[0]
        devices = adb.list_devices()
        print("[自检] adb：%s（%s）" % (first, adb.adb_path))
        print("[自检] 设备：%d 台在线%s" % (
            len(devices), "（%s）" % devices[0][1] if devices else "，接上手机再跑一次"))
        if devices:
            adb.serial = devices[0][0]
            package, name = _self_check_app_name(adb)
            print("[自检] App 名：%s（%s）"
                  % (name or "读不到，日志只念包名", package))
    except Exception as e:                       # noqa: BLE001 —— 自检就是要报
        problems.append("adb：%s" % e)

    try:
        from core import ocr
        started = time.perf_counter()
        ok, seconds, error = ocr.warm_up()
        if ok:
            print("[自检] OCR：%s 预热完成 %.1fs（墙钟 %.1fs）"
                  % (ocr.engine_name(), seconds, time.perf_counter() - started))
        else:
            problems.append("OCR：%s" % error)
    except Exception as e:                       # noqa: BLE001
        problems.append("OCR：%s" % e)

    try:
        import PySide6                               # noqa: F401
        from PySide6.QtWebEngineQuick import QtWebEngineQuick   # noqa: F401
        print("[自检] 内置浏览器：Qt WebEngine 组件齐全")
    except Exception as e:                       # noqa: BLE001 —— 缺了不致命
        problems.append("内置浏览器：%s" % e)

    for text in problems:
        print("[自检] 不通过：%s" % text)
    print("[自检] 结果：%s" % ("通过" if not problems else "未通过"))
    return 0 if not problems else 1


def main(argv=None):
    """返回进程退出码。"""
    _prepare_console()
    args = list(sys.argv[1:] if argv is None else argv)
    if "--self-check" in args:
        return self_check()
    try:
        from ui.app import run
    except ImportError as e:
        print(f"Qt 外壳依赖缺失：{e}")
        print("请先执行：.venv\\Scripts\\python.exe -m pip install -r requirements.txt")
        return 1
    # --qt 是 S5 过渡期的开关，不能留给 QGuiApplication 当命令行参数
    rest = [a for a in args if a != "--qt"]
    return run([sys.argv[0]] + rest)


if __name__ == "__main__":
    sys.exit(main())
