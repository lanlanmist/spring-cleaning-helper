# -*- coding: utf-8 -*-
"""双引擎金标 A/B：同一份语料、同一条产品解析路径，只换 OCR 引擎。

`check_gold.py` 只回答「命中几个」；这里回答「为什么」——同一张图两个引擎各认出
多少行、字母差在哪、每次调用花了多少毫秒。逐行 diff 按文本行序列比对，两侧独有的
行都列出来：丢整行说明是漏检，同一行文字不同说明是识别错字。

解析口径与 `check_gold.py --mode vision` 完全一致（全屏不够就补竖带），所以这里的
成功率能和金标数字直接对齐；`partial` 条目（选项被顶出屏幕的超长题）只记录不进分母。

`--rapid-limit` 用来量「速度换召回」：det 的短边下限（包内默认 736）决定推理面积，
是唯一能真正换速度的旋钮（3.2 结论，见 docs/S3_OCR_SPIKE.md §8.1）。

用法（项目根目录）：
    python tools/bench_ocr.py                        # paddle 与 rapid 都跑
    python tools/bench_ocr.py --engines rapid        # 只跑 rapid
    python tools/bench_ocr.py --rapid-limit 640,576  # 追加 det 档位，得曲线
    python tools/bench_ocr.py --json _bench.json     # 另存逐条明细

退出码：0 正常；3 某个 rapid 档位的解析成功率低于 paddle（3.3 的硬验收）。
"""

import argparse
import difflib
import importlib.util
import json
import os
import statistics
import sys
import time

import numpy as np
from PIL import Image

# 管道重定向时 Python 默认用 GBK 编 stdout，中文会变成替换字符
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import state as page_state   # noqa: E402

DIFF_MAX = 6        # 逐行 diff 每侧最多列几行


def _load_check_gold():
    """同口径的唯一来源按文件路径加载。

    不能 `import check_gold`——那要把 tools 目录塞进 sys.path，会和 paddleocr
    内部的 tools 抢名字（v4-s3-spike 那次 `import paddleocr` 崩掉就是这个）。
    """
    spec = importlib.util.spec_from_file_location(
        "_bench_check_gold", os.path.join(TOOLS, "check_gold.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_gold = _load_check_gold()


class CallTimer:
    """包一层 ocr，记下每次调用的毫秒数。

    `parse_like_vision` 会先用整帧调一次、补竖带时再调若干次，所以第一次就是
    「全屏那一次」，总和是这一题的引擎成本。引擎换档重试的次数也能从条数看出来。
    """

    def __init__(self, run):
        self.run = run
        self.calls = []

    def __call__(self, frame):
        started = time.perf_counter()
        result = self.run(frame)
        self.calls.append((time.perf_counter() - started) * 1000)
        return result

    @property
    def full_ms(self):
        return self.calls[0] if self.calls else 0.0

    @property
    def total_ms(self):
        return sum(self.calls)


def line_texts(lines):
    """只留去首尾空白的文本，diff 用。"""
    return [(text or "").strip() for _box, text in lines or ()]


def diff_lines(left, right):
    """按行序列比对，返回 (只在 left 出现的行, 只在 right 出现的行)。

    用序列而不是集合：同一段文字在页面里出现多次时，集合会把「少了一次」吞掉。
    """
    matcher = difflib.SequenceMatcher(None, left, right, autojunk=False)
    only_left, only_right = [], []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("delete", "replace"):
            only_left.extend(left[i1:i2])
        if tag in ("insert", "replace"):
            only_right.extend(right[j1:j2])
    return only_left, only_right


def plan(engines, rapid_limits):
    """命令行展开成 [(标签, 引擎名, options), ...]。

    limit 档位只对 rapid 有意义（paddle 的 det 尺寸不在本项目控制范围内），
    所以带档位的跑法一律追加在列表尾部、标签带 @数值。
    """
    names = [name.strip() for name in (engines or "").split(",") if name.strip()]
    todo = [(name, name, {}) for name in names]
    for raw in (rapid_limits or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        limit = int(raw)
        todo.append((f"rapid@{limit}", "rapid", {"limit_side_len": limit}))
    return todo


def summarize(rows):
    """汇总：成功率只算非 partial 的，行数与全屏耗时算全部。"""
    scored = [row for row in rows if not row["partial"]]
    hits = sum(1 for row in scored if row["letters_ok"])
    times = [row["parse_ms"] for row in scored] or [0.0]
    return {
        "scored": len(scored),
        "hit": hits,
        "rate": hits / len(scored) if scored else 0.0,
        "mean_ms": statistics.mean(times),
        "median_ms": statistics.median(times),
        "avg_lines": (statistics.mean([row["lines"] for row in rows])
                      if rows else 0.0),
        "mean_full_ms": (statistics.mean([row["full_ms"] for row in rows])
                         if rows else 0.0),
        "avg_ratio": (statistics.mean([row["q_ratio"] for row in scored])
                      if scored else 0.0),
    }


def run_engine(label, name, options, items):
    """跑一整轮语料，返回 {"label", "load_s", "warm_ms", "rows", "texts"}。"""
    started = time.perf_counter()
    ocr = check_gold.make_ocr(name, options)
    load_s = time.perf_counter() - started

    frames = [np.array(Image.open(os.path.join(ROOT, item["path"])).convert("RGB"))
              for item in items]
    # 先热身一帧：onnxruntime 首次推理要建图，计进去会把「第一张」变成最慢的那张。
    warm = CallTimer(ocr)
    warm(frames[0])
    warm_ms = warm.full_ms

    rows, texts = [], {}
    for item, frame in zip(items, frames):
        height, width = frame.shape[:2]
        timer = CallTimer(ocr)
        started = time.perf_counter()
        question, candidates, branch, lines = check_gold.parse_like_vision(
            timer, frame, width, height)
        parse_ms = (time.perf_counter() - started) * 1000
        state, _pos = page_state.detect_state(lines, height)
        got = "".join(sorted(candidates))
        rows.append({
            "id": item["id"], "state": state, "w": width, "h": height,
            "lines": len(lines or ()), "letters": got,
            "gold_letters": item["letters"],
            "letters_ok": got == item["letters"],
            "q_ratio": round(check_gold.head_ratio(item["q_head"], question), 3),
            "full_ms": round(timer.full_ms), "ocr_ms": round(timer.total_ms),
            "parse_ms": round(parse_ms), "calls": len(timer.calls),
            "branch": branch, "partial": bool(item.get("partial")),
        })
        texts[item["id"]] = line_texts(lines)
    return {"label": label, "engine": name, "options": options,
            "load_s": load_s, "warm_ms": warm_ms, "rows": rows, "texts": texts}


def print_engine(result):
    """一张表：每题的引擎成本与结果。"""
    summary = summarize(result["rows"])
    opt = " ".join(f"{k}={v}" for k, v in sorted(result["options"].items()))
    print(f"\n[{result['label']}] 加载 {result['load_s']:.2f}s"
          f"  热身 {result['warm_ms']:.0f}ms" + (f"  {opt}" if opt else ""))
    print(f"  {'id':<22}{'行':>5}{'字母':>9}{'题干':>7}{'全屏':>8}{'总':>7}"
          f"{'调用':>5}  分支")
    for row in result["rows"]:
        mark = "  [不计分]" if row["partial"] else ""
        print(f"  {row['id']:<22}{row['lines']:>5}{row['letters'] or '空':>9}"
              f"{row['q_ratio']:>7.2f}{row['full_ms']:>8}{row['parse_ms']:>7}"
              f"{row['calls']:>5}  {row['branch']}{mark}")
    print(f"  解析成功率 {summary['hit']}/{summary['scored']}"
          f"  平均行数 {summary['avg_lines']:.1f}"
          f"  平均题干 {summary['avg_ratio']:.3f}"
          f"  单题 {summary['mean_ms']:.0f}ms（中位 {summary['median_ms']:.0f}ms）"
          f"  全屏 {summary['mean_full_ms']:.0f}ms")


def print_compare(results):
    """每个非 paddle 档位都和 paddle 比一次；返回 [(标签, base 汇总, 该档汇总)]。"""
    base = next((item for item in results if item["label"] == "paddle"), None)
    if base is None:
        return []
    base_summary = summarize(base["rows"])
    verdicts = []
    for result in results:
        if result is base:
            continue
        summary = summarize(result["rows"])
        print(f"\n对比 paddle -> {result['label']}")
        print(f"  解析成功率 {base_summary['hit']}/{base_summary['scored']}"
              f" -> {summary['hit']}/{summary['scored']}")
        if base_summary["mean_ms"]:
            print(f"  单题耗时   {base_summary['mean_ms']:.0f}ms"
                  f" -> {summary['mean_ms']:.0f}ms"
                  f"（{summary['mean_ms'] / base_summary['mean_ms']:.2f}x）")
        print(f"  平均行数   {base_summary['avg_lines']:.1f}"
              f" -> {summary['avg_lines']:.1f}")
        print(f"  加载耗时   {base['load_s']:.2f}s -> {result['load_s']:.2f}s")
        verdicts.append((result["label"], base_summary, summary))
    return verdicts


def print_diff(left, right):
    """逐行 diff：left 有而 right 没有 / 反之，每侧最多 DIFF_MAX 行。"""
    print(f"\n逐行 diff（{left['label']} vs {right['label']}，"
          f"每侧最多列 {DIFF_MAX} 行）")
    for item_id, left_lines in left["texts"].items():
        right_lines = right["texts"].get(item_id, [])
        only_left, only_right = diff_lines(left_lines, right_lines)
        note = "" if (only_left or only_right) else "  行内容完全一致"
        print(f"  {item_id:<22}{len(left_lines):>4} vs {len(right_lines):>4} 行"
              f"  差异 -{len(only_left)}/+{len(only_right)}{note}")
        for text in only_left[:DIFF_MAX]:
            print(f"    - {text[:48]}")
        for text in only_right[:DIFF_MAX]:
            print(f"    + {text[:48]}")


class Tee:
    """同时往控制台和文件写：控制台受管道编码影响，文件固定 UTF-8 好留档。"""

    def __init__(self, stream, path):
        self.stream = stream
        self.file = open(path, "w", encoding="utf-8")

    def write(self, text):
        self.stream.write(text)
        self.file.write(text)
        return len(text)

    def flush(self):
        self.stream.flush()
        self.file.flush()

    def close(self):
        self.file.close()


def main():
    parser = argparse.ArgumentParser(description="双引擎金标 A/B")
    parser.add_argument("--engines", default="paddle,rapid",
                        help="逗号分隔，默认 paddle,rapid")
    parser.add_argument("--rapid-limit", default="",
                        help="逗号分隔的 det 短边档位（如 640,576）；"
                             "不传则只用包内默认 736")
    parser.add_argument("--no-diff", action="store_true", help="不打印逐行 diff")
    parser.add_argument("--log", help="把整份报告另存为 UTF-8 文本（留档用）")
    parser.add_argument("--json", help="把逐条明细另存为 json")
    args = parser.parse_args()

    if not args.log:
        return run(args)
    # 控制台编码随环境变（PowerShell 管道按 GBK 解子进程输出），文件固定 UTF-8
    tee = Tee(sys.stdout, os.path.join(ROOT, args.log))
    sys.stdout = tee
    try:
        return run(args)
    finally:
        sys.stdout = tee.stream
        tee.close()


def run(args):
    with open(check_gold.GOLD, encoding="utf-8") as f:
        items = json.load(f)["items"]
    print(f"金标 {len(items)} 条  口径 vision（全屏不够就补竖带）")

    results = []
    for label, name, options in plan(args.engines, args.rapid_limit):
        result = run_engine(label, name, options, items)
        print_engine(result)
        results.append(result)

    verdicts = print_compare(results)
    left = next((item for item in results if item["label"] == "paddle"), None)
    right = next((item for item in results if item["label"] == "rapid"), None)
    if left and right and not args.no_diff:
        print_diff(left, right)

    if args.json:
        out = os.path.join(ROOT, args.json)
        with open(out, "w", encoding="utf-8") as f:
            json.dump([{key: value for key, value in result.items()
                        if key != "texts"} for result in results],
                      f, ensure_ascii=False, indent=1)
        print("\n写盘 ->", out)

    failed = [label for label, base_summary, summary in verdicts
              if summary["hit"] < base_summary["hit"]]
    if failed:
        print(f"\nFAIL: {', '.join(failed)} 的解析成功率低于 paddle")
        return 3
    print("\nOK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
