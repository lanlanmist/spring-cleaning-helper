# -*- coding: utf-8 -*-
"""回填历史批次的正确答案：按判分截图重算一次，写回 md 与 xlsx。

背景：S2 刚上线时判分页答案取不到（OCR 把「正确答案：」与字母切成两个
检测框，且孤立单字母会整页漏检），第一批真机记录
（screenshots/20261124_141353）的「正确答案」列全空。代码修好后旧文件不会
自动更新，用这个工具重算回填。

截图文件名 NNN_*.png 的 NNN 就是答题序号，与记录 index 一一对应；题干与
选项从已有的 md 解析回来（xlsx 里没有选项正文），所以两边不会走样。

用法：
    python tools/backfill_answers.py --run-dir screenshots/20261124_141353
    python tools/backfill_answers.py --run-dir ... --dry-run   # 只报告不写盘
    python tools/backfill_answers.py --run-dir ... --force     # 覆盖已有答案
    python tools/backfill_answers.py --run-dir ... --rewrite-only  # 不读图，按 md 重写
    python tools/backfill_answers.py --list                    # 列出可回填的批次

`--rewrite-only` 用于表结构变化（比如加了一列）：不碰 OCR、不改答案，只把
md 重新解析后整体重写，让已有批次的 xlsx 跟上新表头。
"""

import argparse
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from config import SHOT_DIR                              # noqa: E402
from core.exporter import (MD_NAME, MISSING_CORRECT,     # noqa: E402
                           MISSING_QUESTION, XLSX_NAME, SessionExporter)

# numpy / PIL / vision 只在真要读图时才导入：只解析 md 的调用（含单测）
# 不必为 OCR 依赖付代价。
SHOT_SUBDIR = "截图"      # 与 Session 导出时的截图子目录同名

_HEAD_RE = re.compile(r"^##\s+(\d+)\.\s*(.*)$")
_TAIL_RE = re.compile(r"^(.*?)\s{2,}(\d{2}:\d{2}:\d{2})$")
_OPTION_RE = re.compile(r"^- ([A-H])\.\s*(.*)$")
_ANSWER_PREFIX = "**正确答案："
_CREATED_RE = re.compile(r"^- 创建：\s*(.+)$")
_SHOT_RE = re.compile(r"^(\d{3})_")


def _ensure_utf8_stdout():
    """Windows 控制台默认 GBK，中文输出会乱码或抛异常。"""
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass


def _rel(path):
    try:
        return os.path.relpath(path, ROOT).replace("\\", "/")
    except ValueError:
        return path


# ----------------------------------------------------------------------
# markdown 解析：把已存在的记录读回来（含选项正文）
# ----------------------------------------------------------------------
def _parse_head(line):
    """解析「## 3. 单选题  14:15:25」，返回 (index, qtype, time)。"""
    match = _HEAD_RE.match(line.strip())
    if not match:
        return None
    index = int(match.group(1))
    rest = match.group(2).strip()
    tail = _TAIL_RE.match(rest)
    if tail:
        qtype, when = tail.group(1).strip(), tail.group(2)
    else:
        qtype, when = rest, ""
    if qtype in ("题目", MISSING_QUESTION):
        qtype = ""       # 「题目」只是 qtype 缺失时的占位
    return index, qtype, when


def _parse_block(lines):
    """一题的内容块 → 记录（不含 index）。"""
    question_lines, options, correct = [], {}, ""
    for raw in lines:
        text = raw.strip()
        if not text:
            continue
        option = _OPTION_RE.match(text)
        if option:
            options[option.group(1)] = option.group(2)
            continue
        if text.startswith(_ANSWER_PREFIX):
            value = text[len(_ANSWER_PREFIX):].rstrip("*").strip()
            correct = "" if value == MISSING_CORRECT else value
            continue
        if not options and not correct:
            question_lines.append(text)
    return {"question": "\n".join(question_lines), "options": options,
            "correct": correct}


def parse_md(path):
    """读回一个批次的 md，返回 (创建时间, 记录列表)。"""
    if not os.path.isfile(path):
        return None, []
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    created, records, head, block = None, [], None, []
    for line in lines:
        if created is None:
            found = _CREATED_RE.match(line.strip())
            if found:
                created = found.group(1).strip()
                continue
        if line.startswith("## "):
            if head:
                record = {"index": head[0], "qtype": head[1], "time": head[2]}
                record.update(_parse_block(block))
                records.append(record)
            head, block = _parse_head(line), []
        elif head:
            block.append(line)
    if head:
        record = {"index": head[0], "qtype": head[1], "time": head[2]}
        record.update(_parse_block(block))
        records.append(record)
    return created, records


def shot_index(name):
    """截图文件名 NNN_ 的序号，非约定命名返回 None。"""
    match = _SHOT_RE.match(name)
    return int(match.group(1)) if match else None


# ----------------------------------------------------------------------
# 重算答案
# ----------------------------------------------------------------------
class _LogCollector(object):
    """把 `Vision` 的 on_log 收进列表（只关心“标签行重认”这类提示）。"""

    def __init__(self):
        self.logs = []

    def on_log(self, message):
        self.logs.append(str(message))


def make_recoverer():
    """构造一个只做 OCR + 取正确答案的 Vision 实例（惰性导入，避免加载模型）。

    S5.5b 删掉 Tk 后不再是 VisionMixin 子类：`core.vision.Vision` 就是唯一实现，
    hooks 换成收集器，调用方仍按 `recoverer.logs` 取回日志。
    """
    from core.vision import Vision

    collector = _LogCollector()
    recoverer = Vision(hooks=collector)
    recoverer.logs = collector.logs
    return recoverer


def recover_one(recoverer, path):
    """按一张判分截图重算正确答案；返回 (答案或 None, OCR 行数)。"""
    import numpy as np
    from PIL import Image

    frame = np.array(Image.open(path).convert("RGB"))
    lines = recoverer.ocr_frame(frame) or []
    return recoverer.correct_answer(frame, lines), len(lines)


def collect_shots(run_dir):
    """批次目录下 序号 → 截图路径。"""
    paths = {}
    for path in sorted(glob.glob(os.path.join(run_dir, SHOT_SUBDIR, "*.png"))):
        index = shot_index(os.path.basename(path))
        if index is not None:
            paths[index] = path
    return paths


def backfill(run_dir, dry_run=False, force=False, rewrite_only=False,
             say=print):
    """重算并写回一个批次，返回统计字典。"""
    created, records = parse_md(os.path.join(run_dir, MD_NAME))
    stats = {"total": len(records), "filled": 0, "kept": 0,
             "no_shot": 0, "failed": 0}
    if not records:
        say(f"没有可回填的记录：{_rel(os.path.join(run_dir, MD_NAME))}")
        return stats

    if rewrite_only:
        if dry_run:
            say(f"dry-run：可按 md 重写 {len(records)} 题（不读图）。")
            return stats
        exporter = SessionExporter(run_dir,
                                   on_warn=lambda msg: say(f"警告：{msg}"))
        count = exporter.rewrite(records, created=created)
        say(f"已按 md 重写 {count} 题（未读图，答案保持原样）→ "
            f"{_rel(os.path.join(run_dir, MD_NAME))} / "
            f"{_rel(os.path.join(run_dir, XLSX_NAME))}")
        return stats

    shots = collect_shots(run_dir)
    recoverer = make_recoverer()
    say(f"批次 {_rel(run_dir)}：记录 {len(records)} 题 / "
        f"截图 {len(shots)} 张")
    say("")
    say("序号  截图            原答案    新答案  备注")
    for record in records:
        index = record["index"]
        path = shots.get(index)
        old = record.get("correct") or ""
        if old and not force:
            stats["kept"] += 1
            say(f"{index:>4}  {'-':<15} {old:<9} {'-':<6} 已有答案，跳过")
            continue
        if not path:
            stats["no_shot"] += 1
            say(f"{index:>4}  {'-':<15} {old or '-':<9} {'-':<6} 无截图")
            continue
        correct, line_count = recover_one(recoverer, path)
        if correct:
            record["correct"] = correct
            stats["filled"] += 1
            note = f"OCR {line_count} 行"
        else:
            stats["failed"] += 1
            note = f"OCR {line_count} 行，仍未认出"
        say(f"{index:>4}  {os.path.basename(path):<15} {old or '-':<9} "
            f"{correct or '-':<6} {note}")
    for message in recoverer.logs:
        say(f"      · {message}")
    say("")

    if dry_run:
        say("dry-run：未写盘。")
        return stats
    if not stats["filled"]:
        say("没有新取到答案，文件未改动。")
        return stats
    exporter = SessionExporter(run_dir, on_warn=lambda msg: say(f"警告：{msg}"))
    count = exporter.rewrite(records, created=created)
    say(f"已重写 {count} 题 → {_rel(os.path.join(run_dir, MD_NAME))} / "
        f"{_rel(os.path.join(run_dir, '题目与答案.xlsx'))}")
    return stats


def list_runs():
    """列出 screenshots/ 下装了 md 的批次。"""
    runs = sorted(glob.glob(os.path.join(SHOT_DIR, "*", MD_NAME)))
    if not runs:
        print(f"{_rel(SHOT_DIR)}/ 下没有批次记录。")
        return 1
    for path in runs:
        run_dir = os.path.dirname(path)
        created, records = parse_md(path)
        empty = sum(1 for r in records if not r.get("correct"))
        print(f"{_rel(run_dir):<40} {len(records):>3} 题 / "
              f"{empty:>3} 题空答案  创建 {created or '-'}")
    return 0


def main():
    parser = argparse.ArgumentParser(description="按判分截图回填正确答案")
    parser.add_argument("--run-dir", help="批次目录，如 screenshots/20261124_141353")
    parser.add_argument("--dry-run", action="store_true", help="只报告不写盘")
    parser.add_argument("--force", action="store_true", help="覆盖已有答案")
    parser.add_argument("--rewrite-only", action="store_true",
                        help="不读图，仅按 md 重写两个文件（表结构变化后使用）")
    parser.add_argument("--list", action="store_true", help="列出可回填的批次")
    args = parser.parse_args()
    _ensure_utf8_stdout()

    if args.list:
        return list_runs()
    if not args.run_dir:
        parser.print_help()
        return 1
    if not os.path.isdir(args.run_dir):
        print(f"目录不存在：{args.run_dir}")
        return 1
    stats = backfill(args.run_dir, dry_run=args.dry_run, force=args.force,
                     rewrite_only=args.rewrite_only)
    print(f"小结：回填 {stats['filled']} 题 / 保留 {stats['kept']} 题 / "
          f"无截图 {stats['no_shot']} 题 / 失败 {stats['failed']} 题")
    return 0 if not stats["failed"] else 2


if __name__ == "__main__":
    sys.exit(main())
