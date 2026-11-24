# -*- coding: utf-8 -*-
"""OCR 冒烟：只依赖 rapidocr（完全不碰 paddle），用来判定「换引擎后能不能打成单文件 exe」。

它同时是 S3 3.3 的纯净 venv 冒烟和 3.4 的 onefile 冒烟入口：两条验收跑的是同一份代码，
只是前者用 python 跑源码、后者用打包出来的 exe 跑。

用法：
    源码：python tools/ocr_smoke.py [--img PATH] [--models DIR] [--repeat N] [--cls]
    exe ：ocr_smoke.exe            # 图片与模型都由 --add-data 打进 exe，无需外部文件

资源定位顺序（先命令行、后打包内、最后项目内默认）：
    图片：--img  >  <_MEIPASS>/smoke/*.png  >  screenshots/20261124_141353/截图/001_141429.png
    模型：--models  >  <_MEIPASS>/models/rapid  >  rapidocr_onnxruntime 包内自带

退出码：0 链路通；1 资源缺失；2 推理异常。输出固定几行，便于肉眼与脚本同时判读。
"""

import argparse
import os
import sys
import time

# 管道重定向时 Python 会用 GBK 编码 stdout，打包成 exe 后中文字符会直接报
# UnicodeEncodeError；统一改 UTF-8 + replace，让 exe 在管道里也能安稳输出。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

FROZEN = getattr(sys, "frozen", False)
MEIPASS = getattr(sys, "_MEIPASS", None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULT_SHOT = os.path.join(ROOT, "screenshots", "20261124_141353", "截图",
                            "001_141429.png")
MODEL_NAMES = {
    "det": "ch_PP-OCRv4_det_infer.onnx",
    "rec": "ch_PP-OCRv4_rec_infer.onnx",
    "cls": "ch_ppocr_mobile_v2.0_cls_infer.onnx",
}


def first_existing(*paths):
    for path in paths:
        if path and os.path.isfile(path):
            return path
    return None


def bundled_asset():
    """--add-data 会把文件名原样拷进 <_MEIPASS>/smoke/，所以按目录里第一张 png 取。"""
    if not MEIPASS:
        return None
    folder = os.path.join(MEIPASS, "smoke")
    if not os.path.isdir(folder):
        return None
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith(".png"):
            return os.path.join(folder, name)
    return None


def find_asset(cli_path):
    return first_existing(cli_path, bundled_asset(), DEFAULT_SHOT)


def find_models(cli_dir):
    """返回三个 onnx 的绝对路径；都找不到就返回 None，让 rapidocr 用包内自带。"""
    for base in (cli_dir,
                 os.path.join(MEIPASS, "models", "rapid") if MEIPASS else None,
                 os.path.join(ROOT, "models", "rapid")):
        if not base or not os.path.isdir(base):
            continue
        paths = {key: os.path.join(base, name) for key, name in MODEL_NAMES.items()}
        if all(os.path.isfile(p) for p in paths.values()):
            return paths
    return None


def build_engine(models, use_cls):
    from rapidocr_onnxruntime import RapidOCR

    kwargs = {"use_cls": use_cls}
    if models:
        kwargs["det_model_path"] = models["det"]
        kwargs["rec_model_path"] = models["rec"]
        kwargs["cls_model_path"] = models["cls"]
    return RapidOCR(**kwargs)


def describe_rapidocr():
    try:
        import importlib.metadata as meta
        return meta.version("rapidocr-onnxruntime")
    except Exception:
        return "unknown"


def main():
    parser = argparse.ArgumentParser(description="RapidOCR 冒烟（不含 paddle）")
    parser.add_argument("--img", help="要识别的图片路径")
    parser.add_argument("--models", help="外置模型目录（三个 onnx）")
    parser.add_argument("--repeat", type=int, default=1, help="重复识别次数，取平均")
    parser.add_argument("--cls", action="store_true", help="启用方向分类（默认关）")
    args = parser.parse_args()

    asset = find_asset(args.img)
    if not asset:
        print("FAIL: 找不到图片，请用 --img 指定")
        return 1
    models = find_models(args.models)

    print(f"engine=rapidocr-onnxruntime {describe_rapidocr()} frozen={FROZEN}")
    print(f"models={os.path.dirname(models['det']) if models else '<package builtin>'}")
    print(f"asset={asset}")

    start = time.perf_counter()
    try:
        engine = build_engine(models, args.cls)
    except Exception as exc:
        print(f"FAIL: 引擎初始化异常 {type(exc).__name__}: {exc}")
        return 2
    load_s = time.perf_counter() - start

    elapsed = 0.0
    result = None
    for _ in range(max(1, args.repeat)):
        start = time.perf_counter()
        try:
            result, _engine_elapse = engine(asset, use_cls=args.cls)
        except Exception as exc:
            print(f"FAIL: 推理异常 {type(exc).__name__}: {exc}")
            return 2
        elapsed += time.perf_counter() - start

    lines = result or []
    avg = elapsed / max(1, args.repeat)
    print(f"load={load_s:.2f}s ocr={avg:.2f}s lines={len(lines)}")
    for item in lines[:3]:
        text = item[1] if len(item) > 1 else ""
        print(f"head: {text[:40]}")
    print("OK" if lines else "FAIL: 没有识别出任何文本行")
    if (FROZEN and sys.stdin and sys.stdin.isatty()
            and not os.environ.get("OCR_SMOKE_NO_PAUSE")):
        # 双击 exe 时控制台会随进程结束立刻关掉，停一步让人看清结果；
        # 被 build_smoke.py 调用时会设 OCR_SMOKE_NO_PAUSE=1，不会卡住自动化。
        try:
            input("按回车退出...")
        except (EOFError, KeyboardInterrupt):
            pass
    return 0 if lines else 2


if __name__ == "__main__":
    sys.exit(main())
