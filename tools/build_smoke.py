# -*- coding: utf-8 -*-
"""把 tools/ocr_smoke.py 打成 onefile exe，并在干净目录里跑一遍。

这是 S3 3.4 的打包实验入口：V3 时期放弃 PyInstaller 是 paddle 时代的结论
（`--collect-all Cython/skimage/imgaug`、`--hidden-import pyclipper/shapely/lmdb/...`
一路补到模型加载仍失败），换 RapidOCR 后依赖面只剩 onnxruntime + 3 个 onnx，
所以重新验证。判定标准是「干净目录双击能出文本」，不是「构建成功」。

用法（项目根目录）：
    python tools/build_smoke.py              # 产品形态：模型与样图一起打进 exe
    python tools/build_smoke.py --bare       # 最小依赖面：不带 datas，图片走 --img
    python tools/build_smoke.py --no-run     # 只构建不跑

产物：
    _build/smoke/dist/ocr_smoke.exe          单文件 exe
    _build/smoke/run/                        干净运行目录（空目录，确保不依赖源码树）
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

# 子进程（尤其是 exe）输出可能混有 GBK 字节，直接 print 会在中文控制台上炸 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "_build", "smoke")
DIST = os.path.join(WORK, "dist")
BUILD = os.path.join(WORK, "build")
SPEC = os.path.join(WORK, "spec")
RUN = os.path.join(WORK, "run")
ENTRY = os.path.join(ROOT, "tools", "ocr_smoke.py")
MODEL_DIR = os.path.join(ROOT, "models", "rapid")
ASSET = os.path.join(ROOT, "screenshots", "20261124_141353", "截图", "001_141429.png")
MODEL_FILES = ("ch_PP-OCRv4_det_infer.onnx",
               "ch_PP-OCRv4_rec_infer.onnx",
               "ch_ppocr_mobile_v2.0_cls_infer.onnx")
# 这些模块与 rapid 链路无关，留着只会让 exe 变胖（paddle 的 DLL 尤其巨大）
EXCLUDES = ("paddle", "paddleocr", "paddlepaddle", "torch", "matplotlib",
            "pandas", "scipy", "PySide6", "PyQt5", "tkinter", "IPython")


def rapidocr_dir():
    import rapidocr_onnxruntime
    return os.path.dirname(os.path.abspath(rapidocr_onnxruntime.__file__))


def precheck(bare):
    problems = []
    if not os.path.isfile(ENTRY):
        problems.append(f"缺少入口 {ENTRY}")
    try:
        import PyInstaller                                  # noqa: F401
    except ImportError:
        problems.append("PyInstaller 未安装（requirements-full 里有 pyinstaller==6.18.0）")
    if not bare:
        missing = [n for n in MODEL_FILES
                   if not os.path.isfile(os.path.join(MODEL_DIR, n))]
        if missing:
            problems.append(f"models/rapid 缺少 {missing}")
        if not os.path.isfile(ASSET):
            problems.append(f"缺少样图 {ASSET}")
    return problems


def build(bare):
    data = [f"{os.path.join(rapidocr_dir(), 'config.yaml')}"
            f"{os.pathsep}rapidocr_onnxruntime"]
    if not bare:
        data.append(f"{MODEL_DIR}{os.pathsep}models/rapid")
        data.append(f"{ASSET}{os.pathsep}smoke")

    cmd = [sys.executable, "-m", "PyInstaller",
           "--noconfirm", "--clean", "--onefile",
           "--name", "ocr_smoke",
           "--log-level", "WARN",
           "--copy-metadata", "rapidocr-onnxruntime",
           "--copy-metadata", "onnxruntime",
           "--distpath", DIST,
           "--workpath", BUILD,
           "--specpath", SPEC]
    for name in EXCLUDES:
        cmd += ["--exclude-module", name]
    for item in data:
        cmd += ["--add-data", item]
    cmd.append(ENTRY)

    print("构建命令：\n  " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
    started = time.perf_counter()
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    build_s = time.perf_counter() - started
    tail = (proc.stdout or "")[-2000:]
    err = (proc.stderr or "")[-2000:]
    if proc.returncode != 0:
        print(f"构建失败（{build_s:.1f}s）rc={proc.returncode}")
        print(tail or err)
        return None, build_s
    print(f"构建完成 {build_s:.1f}s")
    exe = os.path.join(DIST, "ocr_smoke.exe")
    if not os.path.isfile(exe):
        print("构建结束但找不到 ocr_smoke.exe")
        return None, build_s
    return exe, build_s


def run_clean(exe):
    """在空目录里跑 exe：cwd 与源码树无关，资源只能来自 exe 内部。"""
    shutil.rmtree(RUN, ignore_errors=True)
    os.makedirs(RUN, exist_ok=True)
    started = time.perf_counter()
    env = dict(os.environ, OCR_SMOKE_NO_PAUSE="1")
    proc = subprocess.run([exe], cwd=RUN, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=180,
                          env=env)
    wall_s = time.perf_counter() - started
    print(f"运行 rc={proc.returncode} 墙钟={wall_s:.1f}s cwd={RUN}")
    for line in (proc.stdout or "").strip().splitlines():
        print("  " + line)
    if proc.stderr and proc.stderr.strip():
        for line in proc.stderr.strip().splitlines()[-10:]:
            print("  [stderr] " + line)
    leftovers = os.listdir(RUN)
    print(f"干净目录残留：{leftovers or '无'}")
    return proc, wall_s


def main():
    parser = argparse.ArgumentParser(description="OCR onefile 冒烟打包")
    parser.add_argument("--bare", action="store_true", help="不带 datas（模型用包内自带）")
    parser.add_argument("--no-run", action="store_true", help="只构建不运行")
    args = parser.parse_args()

    problems = precheck(args.bare)
    if problems:
        for p in problems:
            print("前置检查失败：" + p)
        return 1

    exe, build_s = build(args.bare)
    if not exe:
        return 1
    size_mb = os.path.getsize(exe) / 1048576
    print(f"exe={exe} 体积={size_mb:.1f}MB")
    if args.no_run:
        return 0

    proc, wall_s = run_clean(exe)
    ok = proc.returncode == 0 and "OK" in (proc.stdout or "")
    print(f"结论：{'通过' if ok else '未通过'}　"
          f"构建 {build_s:.1f}s　体积 {size_mb:.1f}MB　冷启墙钟 {wall_s:.1f}s")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
