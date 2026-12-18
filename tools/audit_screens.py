# -*- coding: utf-8 -*-
"""全存档审计：把一批历史截图回放一遍，只看“解析结果有没有毛病”。

每拍收口跑一次，替代此前 `_build/auditN.py` 那种一次性脚本（写完就删、
口径还每次略有出入）。回放链路完全复用 tools/replay.analyze：
    读图 → 抹水印 → 全屏 OCR → 判态 → 解析题干选项 → 竖带补槽位

检查项（--check，逗号分隔，默认全开）：

    empty      答题页没有选项，或某个选项文本为空
    junk       选项文本仍带字母前缀 / 行首全角标点残渣
    dot        选项文本以“点 + 中文”开头（字母框残影，如 ".正确"）
    dup        题干末尾还留着选项行（与某选项正文重复）
    gap        选项字母不连续（中间缺字母）
    nocorrect  判分页没取到“正确答案：X”（组结束页不算）
    state      页面状态既不是答题页也不是判分页

用法：

    python tools/audit_screens.py                     # 最近 3 批真机截图
    python tools/audit_screens.py --last 1
    python tools/audit_screens.py --all               # 全存档（很慢，约半小时）
    python tools/audit_screens.py screenshots/20261125_144845
    python tools/audit_screens.py --check empty,dot --report _build/audit.txt

退出码：有问题 1，干净 0（state 不计入失败：首页/加载页本来就不该解析出题）。

只审手机截图：批次目录里的 `ai###_*.png` 是 AI 窗口取证图（PC 屏幕），
会被当成答题页误报，一律跳过。
"""

import argparse
import glob
import importlib.util
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app_state import (STATE_GROUP_END, STATE_QUESTION,  # noqa: E402
                       STATE_RESULT, STATE_SUBMITTED)
from core.band import letters_continuous                   # noqa: E402
from quiz_parser import (LEAD_DOT_CJK_RE,                  # noqa: E402
                         LEAD_PUNCT_RESIDUE_RE, OPTION_PREFIX_RE)

CHECKS = ("empty", "junk", "dot", "dup", "gap", "nocorrect", "state")
# state 只是记账，不计入失败
FAILING = tuple(c for c in CHECKS if c != "state")
RESULT_STATES = (STATE_RESULT,)
DEFAULT_LAST = 3


def _ensure_utf8_stdout():
    """Windows 控制台默认 GBK，中文输出会乱码或抛异常。"""
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass


def _rel(path):
    """尽量输出相对工作区的路径，报告更好读。"""
    try:
        return os.path.relpath(path, ROOT).replace("\\", "/")
    except ValueError:
        return path


def _load_replay():
    """按文件路径加载 tools/replay.py（tools 是命名空间目录，不能当包 import）。"""
    path = os.path.join(ROOT, "tools", "replay.py")
    spec = importlib.util.spec_from_file_location("_audit_replay", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("_audit_replay", module)
    spec.loader.exec_module(module)
    return module


def audit_page(info):
    """给一页回放结果挑毛病，返回 ["EMPTY A", ...]；没问题返回 []。

    info 即 tools/replay.analyze 的返回值，本函数只读其中几个纯数据字段，
    所以能用造出来的字典直接单测（见 tests/test_audit_screens.py）。
    """
    problems = []
    state = info.get("state")
    options = info.get("options") or {}
    question = info.get("question") or ""
    if state == STATE_QUESTION:
        if not options:
            problems.append("EMPTY *")
            return problems
        for letter, item in sorted(options.items()):
            body = str(item.get("text") or "").strip()
            if not body:
                problems.append(f"EMPTY {letter}")
                continue
            if OPTION_PREFIX_RE.match(body) or LEAD_PUNCT_RESIDUE_RE.match(body):
                problems.append(f"JUNK {letter}")
            if LEAD_DOT_CJK_RE.match(body):
                problems.append(f"DOT {letter}")
        if not letters_continuous(options):
            problems.append("GAP " + "".join(sorted(options)))
        for letter, item in sorted(options.items()):
            body = str(item.get("text") or "").strip()
            if len(body) < 2:
                continue
            tail = (r'\s*[A-H]\s*[.。．:：]\s*' + re.escape(body) + r'\s*$')
            if re.search(tail, question):
                problems.append(f"DUP {letter}")
    elif state == STATE_RESULT:
        if not info.get("correct"):
            problems.append("NOCORRECT")
    elif state not in (STATE_GROUP_END, STATE_SUBMITTED):
        problems.append(f"STATE {state}")
    return problems


def _token(problem):
    """把 "EMPTY A" 归一成检查项名，供 --check 过滤与计数。"""
    return problem.split(" ", 1)[0].strip().lower()


def is_phone_shot(path):
    """是否手机截图：`ai` 开头的是 AI 窗口取证图（PC 屏幕），审计时跳过。"""
    return not os.path.basename(path).lower().startswith("ai")


def _png_in(folder):
    return [p for p in sorted(glob.glob(os.path.join(folder, "**", "*.png"),
                                          recursive=True))
            if is_phone_shot(p)]


def collect_shots(paths, last=DEFAULT_LAST, use_all=False):
    """收集要审计的截图：显式路径优先，否则取最近 last 批真机截图。"""
    if paths:
        shots = []
        for raw in paths:
            path = raw if os.path.isabs(raw) else os.path.join(ROOT, raw)
            if os.path.isdir(path):
                shots += _png_in(path)
            elif os.path.isfile(path):
                shots.append(path)
            else:
                shots += sorted(glob.glob(path, recursive=True))
        return shots
    shot_root = os.path.join(ROOT, "screenshots")
    if use_all:
        alt = os.path.join(ROOT, "screenPNG")
        return _png_in(shot_root) + (_png_in(alt) if os.path.isdir(alt) else [])
    # 新批次是目录化的（＜批次＞/截图/*.png + 题目与答案.md），png 可能沉一层，
    # 所以“这个批次有没有图”与取图都得递归看
    batches = [d for d in sorted(os.listdir(shot_root))
               if os.path.isdir(os.path.join(shot_root, d))
               and _png_in(os.path.join(shot_root, d))]
    picked = batches[-last:] if last > 0 else batches
    shots = []
    for name in picked:
        shots += _png_in(os.path.join(shot_root, name))
    return shots


def batch_of(shot):
    """截图所属批次目录（报告的分布统计按它分组）。"""
    parent = os.path.dirname(shot)
    if os.path.basename(parent) == "screenshots":
        return _rel(shot)
    return _rel(parent)


def main(argv=None):
    parser = argparse.ArgumentParser(description="全存档回放审计")
    parser.add_argument("paths", nargs="*",
                        help="目录 / 单图 / 通配符；不填取最近几批")
    parser.add_argument("--last", type=int, default=DEFAULT_LAST,
                        help=f"不填路径时取最近几批（默认 {DEFAULT_LAST}）")
    parser.add_argument("--all", action="store_true",
                        help="扫 screenshots/ 与 screenPNG/ 全部图片（很慢）")
    parser.add_argument("--check", default=",".join(CHECKS),
                        help="逗号分隔的检查项，默认全开：" + ",".join(CHECKS))
    parser.add_argument("--limit", type=int, default=0,
                        help="最多处理几张（0 = 全部）")
    parser.add_argument("--report", help="把结论写到这个文本文件（UTF-8）")
    parser.add_argument("--quiet", action="store_true", help="不打印逐页进度")
    args = parser.parse_args(argv)
    _ensure_utf8_stdout()

    selected = {c.strip().lower() for c in args.check.split(",") if c.strip()}
    unknown = selected - set(CHECKS)
    if unknown:
        print("未知检查项：" + ", ".join(sorted(unknown)))
        return 2

    shots = collect_shots(args.paths, args.last, args.all)
    if args.limit:
        shots = shots[:args.limit]
    if not shots:
        print("没有找到截图。")
        return 2

    replay = _load_replay()
    from ocr_engine import get_ocr                      # 延迟到要用时再建引擎
    engine = get_ocr().name

    out = []
    states = {}
    counts = {c: 0 for c in CHECKS}
    failures = 0
    batches = {}
    head = f"审计 {len(shots)} 张（OCR={engine}）"
    print(head)
    out.append(head)

    for i, shot in enumerate(shots, 1):
        if not args.quiet and i % 10 == 1:
            print(f"  [{i}/{len(shots)}] …", flush=True)
        try:
            info = replay.analyze(shot)
        except Exception as e:                    # 单页失败不该中断整批审计
            line = f"[失败] {_rel(shot)}  {type(e).__name__}: {e}"
            print(line)
            out.append(line)
            failures += 1
            continue
        state = info.get("state")
        states[state] = states.get(state, 0) + 1
        name = batch_of(shot)
        batches[name] = batches.get(name, 0) + 1
        for problem in audit_page(info):
            token = _token(problem)
            if token not in selected:
                continue
            counts[token] = counts.get(token, 0) + 1
            if token in FAILING:
                failures += 1
            line = f"[{problem}] {_rel(shot)}"
            print(line)
            out.append(line)
        del info                                  # 及时放掉整帧，几百张也不涨内存

    summary = ["", f"批次 {len(batches)} 个：" + "，".join(
        f"{k} {v} 张" for k, v in sorted(batches.items()))]
    summary.append("状态 " + "，".join(f"{k}={v}"
                                       for k, v in sorted(states.items())))
    summary.append("检查 " + " · ".join(f"{c.upper()} {counts[c]}"
                                        for c in CHECKS if c in selected))
    verdict = "通过" if not failures else f"有 {failures} 处待查"
    summary.append("结论 " + verdict + "（state 不计入失败，仅记账）")
    for line in summary:
        print(line)
    out.extend(summary)

    if args.report:
        os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
        print(f"报告 → {args.report}")

    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
