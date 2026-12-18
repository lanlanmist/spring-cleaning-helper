# -*- coding: utf-8 -*-
"""题干里的代码块（V4 S6b-4）：靠题目自带的「复制」按钮取回完整代码。

真机背景（2026-11-27 用户报障）：题库 App 的代码块**不换行**，超出屏幕
右缘的部分直接看不到。那道 SQL 题的屏幕上只有

    SELECT * FROM employees WHERE salary

而完整语句是 `SELECT * FROM employees WHERE salary > 10000;` —— 豆包
看到 `WHERE salary` 后面什么都没了，回“题目不完整，无法作答”。

代码块右上角有「复制」按钮（旁边是语言标签 `sql`），点一下手机剪贴板
就有了完整原文；scrcpy 5.x 默认把手机剪贴板同步到电脑，于是电脑侧
`pyperclip.paste()` 就能读到（实测点击后 0.11s 到达）。

本模块只做两件不需要手机的事：

- `find_copy_buttons`：从 OCR 行里认出这些按钮（整行只有“复制/拷贝/Copy”，
  且靠屏幕右侧——题干正文里的“复制”不会单独成行，也不会贴在最右边）；
- `compose`：把取到的原文附到发题文本末尾，并去掉“被屏幕右缘截断”的
  标注（既然拿到了完整版，那句标注只会让模型以为还缺东西）。

点击与读剪贴板留在 `core/session.py`（它有 Device 与停止信号）。
"""

import re


COPY_LABELS = ("复制", "拷贝", "copy", "复制代码")
COPY_MIN_X_RATIO = 0.55   # 按钮在代码块右上角：中心横坐标要落在屏幕右侧
CLIPBOARD_TRIES = 15      # 等 scrcpy 把手机剪贴板推过来：15 × 0.1s = 1.5s
CLIPBOARD_POLL_S = 0.1

# 附在发题文本里的说明：告诉模型“以下面这段为准”
CODE_NOTE = ("（说明：上面题干里的代码可能被屏幕右缘裁断或有识别错字；"
             "下面是从题目代码块“复制”按钮取到的原文，请以它为准。）")
CODE_HEAD = "--- 代码块 %d ---"

# 点「复制」前先把电脑剪贴板写成这个记号。不这么做就分不清“点了但页面没反应”
# 与“复制成功了，但设备端剪贴板内容跟上次一样”——scrcpy 把手机剪贴板推过来
# 时可能按“内容变没变”去重，两种情况读到的都是同一句话。
SENTINEL = "__cleanhelper_copy_probe__"

_paste = None             # 惰性取得的 pyperclip.paste（读失败不影响主流程）


def center(box):
    """OCR 四点框 → 中心点（整数像素）。"""
    xs = [point[0] for point in box]
    ys = [point[1] for point in box]
    return (int(sum(xs) / len(xs)), int(sum(ys) / len(ys)))


def label_key(text):
    """把 OCR 行归一化成可比较的按钮名：去掉空格与标点、转小写。

    “复制”按钮偶尔会被识别成 `复制.` 或 `Copy `。但题干正文里的
    “点击复制按钮”归一化后不在白名单里，所以不会误点。
    """
    return re.sub(r"\W", "", (text or "")).lower()


def find_copy_buttons(ocr_lines, frame_w):
    """找出代码块的「复制」按钮，按从上到下排序，返回 `[((x, y), 文本)]`。

    判据两条，缺一不可：归一化后**整个行**就是“复制/拷贝/Copy/复制代码”
    （题干正文里的“点击复制按钮”不算），且中心落在屏幕右侧
    `COPY_MIN_X_RATIO` 之外。
    """
    buttons = []
    for box, text in ocr_lines or []:
        if label_key(text) not in COPY_LABELS:
            continue
        pos = center(box)
        if frame_w and pos[0] < frame_w * COPY_MIN_X_RATIO:
            continue
        buttons.append((pos, (text or "").strip()))
    buttons.sort(key=lambda item: item[0][1])
    return buttons


def compose(question_text, blocks, edge_tips=()):
    """把取到的代码块原文附到题干末尾；`blocks` 为空时原样返回。

    `edge_tips` 是“代码行被屏幕右缘截断”的标注串，一并清掉：完整原文已经
    在下面了，留着标注会让模型以为还缺内容。
    """
    blocks = [str(block).strip() for block in (blocks or []) if str(block).strip()]
    if not blocks:
        return question_text
    text = question_text or ""
    for tip in edge_tips or ():
        if tip:
            text = text.replace(tip, "")
    parts = [text.rstrip(), "", CODE_NOTE]
    for index, block in enumerate(blocks, 1):
        if len(blocks) > 1:
            parts.append(CODE_HEAD % index)
        parts.append(block)
    return "\n".join(parts)


def read_clipboard():
    """读 Windows 剪贴板；pyperclip 缺失或读失败一律返回空串。"""
    global _paste
    if _paste is None:
        try:
            import pyperclip
        except ImportError:
            return ""
        _paste = pyperclip.paste
    try:
        return _paste() or ""
    except Exception:
        return ""


def write_clipboard(text):
    """把文本写进 Windows 剪贴板；写不进去返回 False（调用方退回比对旧内容）。"""
    try:
        import pyperclip
        pyperclip.copy(text)
    except Exception:
        return False
    return True
