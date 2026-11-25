# -*- coding: utf-8 -*-
"""S3 探针：同一批真图分别跑 Paddle 与 RapidOCR，落 JSON 供对比。

用途：换引擎前先量「加载耗时 / 逐图耗时 / 判分页答案是否一致 / 答题页选项是否一致」，
结论记录在 `docs/S3_OCR_SPIKE.md`。S3 3.0b 补答题页金标、3.3 出正式 bench 时继续复用。

用法（在项目根目录）：
    python tools/spike_ocr.py paddle              # 走产品同一条 core.ocr 路径，测试探针口径
    python tools/spike_ocr.py rapid 1             # RapidOCR，1 倍缩放，带方向分类
    python tools/spike_ocr.py rapid 1 ncls        # 关掉方向分类（默认候选）

输出：`_spike_<tag>.json`（加载耗时 + 逐图耗时/行数/页面状态/答案或选项字母）。
"""

import glob
import json
import os
import sys
import time

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import ocr as ocr_pool                # noqa: E402
from core import state as page_state            # noqa: E402
from core.ocr.base import text_lines           # noqa: E402
from image_clean import remove_watermark       # noqa: E402
from quiz_parser import parse_question_page    # noqa: E402

RESULT_STATES = ("result", "group_end", "submitted")
RESULT_DIR = os.path.join(ROOT, "screenshots", "20261124_141353", "截图")
ANSWER_DIRS = (
    os.path.join(ROOT, "screenshots", "20261019_150240"),
    os.path.join(ROOT, "screenPNG", "水印抹除测试"),
    os.path.join(ROOT, "screenPNG", "截图页面测试"),
)
ANSWER_GLOB_EXTRA = os.path.join(ROOT, "screenPNG", "screen-*.png")


def collect_images():
    """判分页固定取 S2 那批 10 张；答题页取各历史目录（只保留存在的那几组）。"""
    shots = sorted(glob.glob(os.path.join(RESULT_DIR, "*.png")))
    answers = []
    for folder in ANSWER_DIRS:
        if os.path.isdir(folder):
            answers += sorted(glob.glob(os.path.join(folder, "*.png")))
    answers += sorted(glob.glob(ANSWER_GLOB_EXTRA))
    return [("判分页", p) for p in shots] + [("答题页", p) for p in answers]


def analyze(lines, frame_h, frame_w):
    state, _pos = page_state.detect_state(lines, frame_h)
    info = {"state": state, "lines": len(lines), "letters": ""}
    if state in RESULT_STATES:
        info["correct"] = page_state.extract_correct_answer(lines)
    else:
        question, options = parse_question_page(lines, frame_w, frame_h)
        info["q_len"] = len(question or "")
        info["letters"] = "".join(sorted(options))
        info["q_head"] = (question or "")[:40]
    return info


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "paddle"
    upscale = float(sys.argv[2]) if len(sys.argv) > 2 else 1
    use_cls = not (len(sys.argv) > 3 and sys.argv[3] == "ncls")
    start = time.perf_counter()
    engine = ocr_pool.get_engine({"ocr_engine": which,
                                  "ocr_engine_options": {"upscale": upscale,
                                                         "use_cls": use_cls}})
    load_s = time.perf_counter() - start
    tag = f"{engine.name if use_cls else engine.name + 'nocl'}_x{upscale:g}"
    print(f"{tag}: 加载 {load_s:.1f}s")

    rows = []
    for kind, path in collect_images():
        frame = np.array(Image.open(path).convert("RGB"))
        start = time.perf_counter()
        lines = text_lines(engine.ocr(remove_watermark(frame)))
        elapsed = time.perf_counter() - start
        row = {"tag": tag, "kind": kind, "shot": os.path.basename(path),
               "dir": os.path.basename(os.path.dirname(path)),
               "w": frame.shape[1], "h": frame.shape[0],
               "ms": round(elapsed * 1000, 1), "line_count": len(lines)}
        row.update(analyze(lines, frame.shape[0], frame.shape[1]))
        rows.append(row)
        print(f"  {row['shot']:<24} {row['ms']:>7.1f}ms  行 {row['line_count']:>3}"
              f"  {row['state']:<10} {row.get('correct') or row.get('letters', '')}")

    out = os.path.join(ROOT, f"_spike_{tag}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"load_s": load_s, "rows": rows}, f,
                  ensure_ascii=False, indent=1)
    print("写盘 ->", out)


if __name__ == "__main__":
    main()
