# -*- coding: utf-8 -*-
"""ui 包：Qt/QML 外壳（V4 S5 起）。

与 `core` 的分工：core 只做业务、零 UI 依赖；这里只做呈现与输入，
把 core 的结果画出来、把用户的操作翻译成 core 的调用。

过渡期约定（S5.1 ~ S5.4）：Tk 外壳（`ocr_app*.py`）仍在，入口
`main.py` 默认走 Tk，加 `--qt` 才起这里的空壳；到 S5.5 反过来。
"""
