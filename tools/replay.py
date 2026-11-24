# -*- coding: utf-8 -*-
"""离线回放：不连手机，把一张历史截图从头到尾跑一遍视觉链路。

做的事和 automation._one_round 的"看图"部分完全一致：
    读图 → 抹水印 → 全屏 OCR → 判态 → (答题页) 解析题干选项 → 竖带补槽位
                              → (判分页) 提取正确答案

用途有三：
1. 调阈值：叠加层（core.overlay）把识别框/竖带/槽位/点击点画出来，秒级反馈，
   不用再连手机反复试；
2. 做回归：--dump-json 把 OCR 结果录成夹具，tests/ 就能脱离 OCR 跑断言；
3. 比引擎：S3 换 OCR 时，同一批图跑两遍即可对比行数、解析结果与耗时。

用法：
    python tools/replay.py --shot screenshots/20261112_100511/003_100721.png
    python tools/replay.py --shot x.png --overlay _out/x.png --json _out/x.json
    python tools/replay.py --dir screenshots/20261109_144437 --limit 8
    python tools/replay.py --shot x.png --dump-json tests/fixtures/q_01.json
"""

import argparse
import glob
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np                                       # noqa: E402
from PIL import Image                                    # noqa: E402

from app_state import (STATE_GROUP_END, STATE_QUESTION,  # noqa: E402
                       STATE_RESULT, STATE_SUBMITTED)
from core import band as page_band                       # noqa: E402
from core import state as page_state                     # noqa: E402
from core.overlay import save_overlay                    # noqa: E402
from image_clean import remove_watermark                 # noqa: E402
from layout_profile import DEFAULT_LAYOUT                # noqa: E402
from ocr_engine import get_ocr                           # noqa: E402
from quiz_parser import parse_question_page              # noqa: E402

RESULT_STATES = (STATE_RESULT, STATE_GROUP_END, STATE_SUBMITTED)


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


def ocr_lines_of(frame):
    """全屏 OCR（含抹水印），返回 [(box, text), ...]。"""
    result = get_ocr().ocr(remove_watermark(frame), cls=False)
    if not result or not result[0]:
        return []
    return [(line[0], line[1][0]) for line in result[0]]


def letters_continuous(options):
    """选项字母是否从 A 起连续（缺字母说明有选项没识别出来）。"""
    letters = sorted(options)
    return letters == [chr(ord("A") + i) for i in range(len(letters))]


def serialize_lines(lines):
    """把 OCR 结果转成可 JSON 序列化的纯 Python 结构。"""
    return [[[[float(p[0]), float(p[1])] for p in box], str(text)]
            for box, text in lines]


def analyze(path):
    """跑完整条视觉链路，返回一次性包含所有中间结果的字典。"""
    img = Image.open(path).convert("RGB")
    frame = np.array(img)
    frame_h, frame_w = frame.shape[:2]

    t0 = time.time()
    lines = ocr_lines_of(frame)
    ocr_ms = (time.time() - t0) * 1000.0

    state, state_pos = page_state.detect_state(lines, frame_h)
    band_w = max(1, int(frame_w * DEFAULT_LAYOUT.option_band_ratio))
    debug = {"ocr_boxes": lines,
             "band": (0, 0, band_w, frame_h),
             "slots": [],
             "click": state_pos,
             "state": state}
    info = {"shot": _rel(path), "frame_w": frame_w, "frame_h": frame_h,
            "state": state, "ocr_ms": round(ocr_ms, 1),
            "ocr_line_count": len(lines), "band_w": band_w,
            "question": None, "options": {}, "slots": [], "correct": None}

    if state == STATE_QUESTION:
        question, options = parse_question_page(lines, frame_w, frame_h)
        slots = []
        # 字母缺失/不连续：按左侧竖带补齐槽位重解一次。宽度自适应与
        # 取舍规则完全复用产品的 core.band，不在这里另写一份。
        if not (len(options) >= 2 and letters_continuous(options)):
            slots, band_w = page_band.pick_band_slots(
                lambda w: ocr_lines_of(np.ascontiguousarray(frame[:, :w])),
                frame_w)
            debug["band"] = (0, 0, band_w, frame_h)
            info["band_w"] = band_w
            if slots:
                q_new, opts_new = parse_question_page(lines, frame_w, frame_h,
                                                      slot_hint=slots)
                better = (len(opts_new) > len(options)
                          or (len(opts_new) == len(options)
                              and not letters_continuous(options)
                              and letters_continuous(opts_new)))
                if better:
                    question, options = q_new or question, opts_new
        debug["slots"] = slots
        info.update(question=question, slots=slots,
                    options={k: {"text": v["text"], "pos": list(v["pos"])}
                             for k, v in sorted(options.items())})
    elif state in RESULT_STATES:
        info["correct"] = page_state.extract_correct_answer(lines)

    info["_img"] = img
    info["_frame"] = frame
    info["_debug"] = debug
    return info


def report(info):
    """打印一张图的分析结论。"""
    print(f"图     {info['shot']}   {info['frame_w']}x{info['frame_h']}")
    print(f"状态   {info['state']}")
    print(f"OCR    {info['ocr_line_count']} 行 / {info['ocr_ms']:.0f} ms")
    if info["state"] == STATE_QUESTION:
        q = info["question"] or ""
        print(f"题干   {q[:60]}{'…' if len(q) > 60 else ''}")
        opts = info["options"]
        print(f"选项   {', '.join(opts) if opts else '（无）'}")
        for letter, item in opts.items():
            text = item["text"]
            print(f"       {letter}. {text[:46]}{'…' if len(text) > 46 else ''}"
                  f"   @({item['pos'][0]:.0f},{item['pos'][1]:.0f})")
        if info["slots"]:
            print("槽位   " + ", ".join(f"{c}@{y:.0f}"
                                        for c, y in info["slots"]))
            print(f"竖带   {info['band_w']}px（屏宽 {info['frame_w']}px）")
    elif info["state"] in RESULT_STATES:
        print(f"判分   正确答案 = {info['correct'] or '（未识别）'}")
    else:
        print("提示   状态未知，前 5 行文本：")
        for _, text in (info["_debug"]["ocr_boxes"] or [])[:5]:
            print(f"       {text}")


def dump_fixture(info, path):
    """把 OCR 结果录成夹具 JSON（不存图片，几十 KB）。"""
    expect = {}
    if info["state"] == STATE_QUESTION:
        # letters：带竖带补齐后的最终结果；letters_direct：仅全屏 OCR 的直读结果
        _, direct = parse_question_page(info["_debug"]["ocr_boxes"],
                                        info["frame_w"], info["frame_h"])
        expect["letters"] = sorted(info["options"])
        expect["letters_direct"] = sorted(direct)
        expect["qtype"] = (info["question"] or "").split("]")[0].lstrip("[")
    elif info["state"] in RESULT_STATES:
        expect["correct"] = info["correct"]
    fixture = {"shot": info["shot"], "frame_w": info["frame_w"],
               "frame_h": info["frame_h"], "state": info["state"],
               "ocr_lines": serialize_lines(info["_debug"]["ocr_boxes"]),
               "expect": expect}
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(fixture, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(f"夹具 → {path}")


def run_one(path, args):
    info = analyze(path)
    report(info)
    stem = os.path.splitext(os.path.basename(path))[0]
    if args.overlay:
        out = args.overlay
    elif args.outdir:
        out = os.path.join(args.outdir, f"{stem}_overlay.png")
    else:
        out = None
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        save_overlay(info["_img"], info["_debug"], out, scale=1.0)
        print(f"叠加   → {args.outdir or out}")
    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)),
                    exist_ok=True)
        payload = {k: v for k, v in info.items() if not k.startswith("_")}
        payload["ocr_lines"] = serialize_lines(info["_debug"]["ocr_boxes"])
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"JSON   → {args.json}")
    if args.dump_json:
        dump_fixture(info, args.dump_json)
    print()
    return info


def main():
    parser = argparse.ArgumentParser(description="离线回放历史截图")
    parser.add_argument("--shot", help="单张截图路径")
    parser.add_argument("--dir", help="目录，批量回放其中的 png")
    parser.add_argument("--limit", type=int, default=0,
                        help="批量模式最多处理几张（0 = 全部）")
    parser.add_argument("--overlay", help="叠加层输出路径（单张模式）")
    parser.add_argument("--outdir", help="叠加层输出目录")
    parser.add_argument("--json", help="分析结果 JSON 输出路径")
    parser.add_argument("--dump-json", help="录制测试夹具的输出路径")
    args = parser.parse_args()
    _ensure_utf8_stdout()

    if not args.shot and not args.dir:
        parser.print_help()
        return 1

    if args.shot:
        run_one(args.shot, args)
        return 0

    shots = sorted(glob.glob(os.path.join(args.dir, "*.png")))
    if args.limit:
        shots = shots[:args.limit]
    if not shots:
        print(f"目录里没有 png：{args.dir}")
        return 1
    print(f"批量回放 {len(shots)} 张（{_rel(args.dir)}）\n")
    counts = {}
    for i, shot in enumerate(shots, 1):
        print(f"--- [{i}/{len(shots)}] ---")
        info = run_one(shot, args)
        counts[info["state"]] = counts.get(info["state"], 0) + 1
    print("状态分布：" + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
