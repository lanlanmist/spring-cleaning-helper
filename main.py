# -*- coding: utf-8 -*-
"""程序入口（V4 S5.5b 起）。

只剩一件事：把 Qt 外壳跑起来。Tk 过渡外壳与它的九个模块已在 S5.5b 删除，
`--qt` 开关保留为兼容参数——旧快捷方式带着它启动也不会报错。

依赖缺失时给一条可执行的提示，而不是抛 ImportError 后一闪而过。
"""

import sys


def main(argv=None):
    """返回进程退出码。"""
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
