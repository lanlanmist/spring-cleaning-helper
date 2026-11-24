# -*- coding: utf-8 -*-
"""用人工金标核对「选项字母集合 + 题干开头」，可切 paddle / rapid 对比。

金标在 `tests/fixtures/gold_answers.json`，由人眼看图逐条填写（S3 3.0b）。
两项指标分开看，才能区分是 OCR 的问题还是解析的问题：
    letters  端到端（OCR + 竖带槽位）拿到的选项字母集合是否等于金标
    q_head   题干前 N 字与金标的字符相似度（difflib，去标点空格后比较）

默认走 `--mode vision`，复刻 `VisionMixin._parse_page`：全屏解析后字母不连续
就裁左竖带直读槽位再解析一次，取更优解——这才是 App 真实拿到的结果。
三种对照口径：
    full   只跑全屏解析（旧口径）
    vision App 现状：字母连续且≥２个就提前返回，否则竖带补位
    auto   全屏拿到少于 4 个字母才跑竖带（截断的 AB 也会补）——3.2 的候选方案
    band   无条件信任竖带槽位（过于激进，会丢掉全屏本来正确的字母）

用法（项目根目录）：
    python tools/check_gold.py rapid
    python tools/check_gold.py rapid --mode auto
    python tools/check_gold.py paddle --mode full --json _gold_paddle.json
"""

import argparse
import difflib
import json
import os
import re
import sys
import time

import numpy as np
from PIL import Image

# 被重定向到管道时 Python 默认用 GBK 编 stdout，中文会变成替换字符
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import state as page_state            # noqa: E402
from core.band import pick_band_slots          # noqa: E402
from image_clean import remove_watermark       # noqa: E402
from quiz_parser import parse_question_page    # noqa: E402

GOLD = os.path.join(ROOT, "tests", "fixtures", "gold", "answers.json")
MODEL_DIR = os.path.join(ROOT, "models", "rapid")
MODEL_NAMES = ("ch_PP-OCRv4_det_infer.onnx",
               "ch_PP-OCRv4_rec_infer.onnx",
               "ch_ppocr_mobile_v2.0_cls_infer.onnx")
HEAD_CHARS = 20
NOISE = re.compile(r"[\s，。、：；？！（）()“”\"'‘’《》<>,.:;?!/\\|\[\]【】…—\-_]+")


def normalize(text):
    return NOISE.sub("", text or "")


def strip_tag(text):
    """去掉题面自带的「单选题 1/5 [题目：]」之类前缀。"""
    cleaned = normalize(text)
    changed = True
    while changed and cleaned:
        changed = False
        for tag in ("单选题", "多选题", "判断题", "填空题", "题目"):
            if cleaned.startswith(tag):
                cleaned = cleaned[len(tag):]
                changed = True
    return cleaned


def head_ratio(gold_head, text):
    """在题干里滑窗找与金标最像的一段。

    不能只比前缀：现有 `parse_question_page` 会题型标签、甚至首选项正文一起并进题干，
    前缀比对会把这种拼接当成识别错误（两个引擎得分会一模一样地偏低），滑窗才是干净的量。
    """
    gold = strip_tag(gold_head)
    got = strip_tag(text)
    if not gold:
        return 1.0
    if len(got) <= len(gold):
        return difflib.SequenceMatcher(None, gold, got).ratio()
    matcher = difflib.SequenceMatcher(None)
    matcher.set_seq2(gold)
    best = 0.0
    for start in range(0, len(got) - len(gold) + 1):
        matcher.set_seq1(got[start:start + len(gold)])
        if matcher.real_quick_ratio() <= best or matcher.quick_ratio() <= best:
            continue
        best = max(best, matcher.ratio())
    return best


def letters_continuous(options):
    """选项字母是否从 A 起连续（缺字母说明有选项没识别出来）。"""
    letters = sorted(options)
    return letters == [chr(ord("A") + i) for i in range(len(letters))]


MAX_SLOTS = 4   # 四选一；判断题实际只有 2 个，多跑一次竖带只是多花一点时间


def parse_like_vision(ocr, frame, frame_w, frame_h, band_rule="gate"):
    """复刻 `VisionMixin._parse_page`，返回 (题干, 选项, 分支, 全屏 OCR 行)。

    竖带槽位的宽度按 layout 各档自适应（core.band），和 App 完全一致；
    直接比全屏解析会让结果偏悲观——“字母不连续就用竖带补位”本来就是
    产品路径的一部分，金标核对不能把它排除在外。

    band_rule:
        gate   现状：全屏字母连续且≥２个就提前返回（截断的 AB 也算连续）
        auto   全屏不足 4 个字母才跑竖带（补截断），仍取更优解
        always 无条件信任竖带槽位
    """
    lines = ocr(frame)
    question, options = parse_question_page(lines, frame_w, frame_h)
    enough = len(options) >= 2 and letters_continuous(options)
    if band_rule == "gate" and enough:
        return question, options, "full", lines
    if band_rule == "auto" and len(options) >= MAX_SLOTS:
        return question, options, "full", lines
    slots, band_w = pick_band_slots(
        lambda bw: ocr(np.ascontiguousarray(frame[:, :bw])), frame_w)
    if not slots:
        return question, options, "full", lines
    q_new, opts_new = parse_question_page(lines, frame_w, frame_h,
                                          slot_hint=slots)
    if band_rule == "always":
        return q_new or question, opts_new, f"band:{band_w}", lines
    better = (len(opts_new) > len(options)
              or (len(opts_new) == len(options)
                  and not letters_continuous(options)
                  and letters_continuous(opts_new)))
    if better:
        return q_new or question, opts_new, f"band:{band_w}", lines
    return question, options, "full", lines


def make_rapid():
    from rapidocr_onnxruntime import RapidOCR
    paths = [os.path.join(MODEL_DIR, name) for name in MODEL_NAMES]
    kwargs = {"use_cls": False}
    if all(os.path.isfile(p) for p in paths):
        kwargs.update(det_model_path=paths[0], rec_model_path=paths[1],
                      cls_model_path=paths[2])
    return lambda frame: _rapid_lines(RapidOCR(**kwargs), frame)


def _rapid_lines(engine, frame):
    result, _ = engine(remove_watermark(frame), use_cls=False)
    return [(item[0], item[1]) for item in (result or [])]


def make_paddle():
    from ocr_engine import get_ocr
    engine = get_ocr()

    def run(frame):
        result = engine.ocr(remove_watermark(frame), cls=False)
        if not result or not result[0]:
            return []
        return [(line[0], line[1][0]) for line in result[0]]
    return run


def main():
    parser = argparse.ArgumentParser(description="金标核对（letters + q_head）")
    parser.add_argument("engine", choices=("rapid", "paddle"))
    parser.add_argument("--mode", choices=("vision", "full", "auto", "band"),
                        default="vision",
                        help="vision=App 现状（默认） full=只看全屏 "
                             "auto=不足 4 个字母就补竖带 band=无条件信任竖带")
    parser.add_argument("--json", help="把逐条结果另存为 json")
    args = parser.parse_args()

    with open(GOLD, encoding="utf-8") as f:
        items = json.load(f)["items"]

    started = time.perf_counter()
    ocr = make_rapid() if args.engine == "rapid" else make_paddle()
    load_s = time.perf_counter() - started
    print(f"engine={args.engine} load={load_s:.2f}s 金标 {len(items)} 条")

    rows = []
    scored = 0
    letters_hit = 0
    ratios = []
    for item in items:
        path = os.path.join(ROOT, item["path"])
        frame = np.array(Image.open(path).convert("RGB"))
        h, w = frame.shape[:2]
        start = time.perf_counter()
        if args.mode == "full":
            lines = ocr(frame)
            question, options = parse_question_page(lines, w, h)
            branch = "full"
        else:
            rule = {"vision": "gate", "auto": "auto", "band": "always"}
            question, options, branch, lines = parse_like_vision(
                ocr, frame, w, h, band_rule=rule[args.mode])
        ms = (time.perf_counter() - start) * 1000
        state, _pos = page_state.detect_state(lines, h)
        got = "".join(sorted(options))
        ratio = head_ratio(item["q_head"], question)

        row = {"id": item["id"], "state": state, "w": w, "h": h,
               "ms": round(ms), "letters": got, "gold_letters": item["letters"],
               "q_ratio": round(ratio, 3), "partial": bool(item.get("partial")),
               "branch": branch}
        row["letters_ok"] = got == item["letters"]
        rows.append(row)

        if item.get("partial"):
            print(f"  [跳过评分] {row['id']:<22} state={state:<9} "
                  f"letters={got or '空'}(金标 {item['letters']}) q={ratio:.2f} "
                  f"{branch} {row['ms']}ms")
            continue
        scored += 1
        letters_hit += 1 if row["letters_ok"] else 0
        ratios.append(ratio)
        mark = "OK  " if row["letters_ok"] else "MISS"
        print(f"  {mark} {row['id']:<22} state={state:<9} letters={got or '空'}"
              f"(金标 {item['letters']}) q={ratio:.2f} {branch} {row['ms']}ms")

    avg_ratio = sum(ratios) / len(ratios) if ratios else 0.0
    print(f"\n字母命中 {letters_hit}/{scored}  题干前 {HEAD_CHARS} 字平均相似度 "
          f"{avg_ratio:.3f}  ({args.engine})")

    if args.json:
        out = os.path.join(ROOT, args.json)
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"engine": args.engine, "mode": args.mode,
                       "letters_hit": letters_hit, "scored": scored,
                       "avg_q_ratio": round(avg_ratio, 4),
                       "rows": rows}, f, ensure_ascii=False, indent=1)
        print("写盘 ->", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
