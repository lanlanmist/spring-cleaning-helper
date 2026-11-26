# -*- coding: utf-8 -*-
"""程序入口。

V4 S4.5 起默认仍走 Tk 过渡适配器；S5.1 起可用 `python main.py --qt` 起
Qt 空壳（窗口尺寸/位置/置顶记忆）。两条链路并存到 S5.5——那时 Qt 成为
默认、Tk 全套删除，这里只剩一行。
"""

import os
import sys


def main(argv=None):
    """返回进程退出码；`--qt` 走 Qt 外壳，其余情况一律按 Tk。"""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--qt" in args:
        # 必须在 import config / ui.app 之前：config 据此跳过 Tk 专用的 DPI 设置
        os.environ["CLEANHELPER_QT_SHELL"] = "1"
        try:
            from ui.app import run as run_qt
        except ImportError as e:
            print(f"Qt 外壳依赖缺失：{e}")
            print("请先执行：.venv\\Scripts\\python.exe -m pip install -r requirements.txt")
            return 1
        # --qt 是本脚本的开关，不能留给 QGuiApplication 当命令行参数
        rest = [a for a in args if a != "--qt"]
        return run_qt([sys.argv[0]] + rest)
    from ocr_app_tk import run
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
