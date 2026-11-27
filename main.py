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


def main(argv=None):
    """返回进程退出码。"""
    _prepare_console()
    args = list(sys.argv[1:] if argv is None else argv)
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
