# -*- coding: utf-8 -*-
"""把整应用程序打成 onedir 目录（V4 S9 打包发版）。

S3 3.4 的 `tools/build_smoke.py` 只打 OCR 冒烟入口（onefile、85.9MB、能跑通），
证明了「换 RapidOCR 之后 PyInstaller 不再卡在模型加载」。本脚本把它扩到整个
应用：Qt/QML 外壳 + Qt WebEngine + RapidOCR + adb/scrcpy。

**目录布局**（`config.BASE_DIR` 在冻结后就是 exe 所在目录，所以旁挂的这几样
必须躺在 exe 旁边，而不是 `_internal/` 里）：

    _build/dist/大扫除小助手/
        大扫除小助手.exe
        _internal/            PyInstaller 私有内容（Python、PySide6、DLL…）
        adb/                  adb.exe / scrcpy.exe / 配套 dll（config.ADB_DIR）
        models/rapid/         三个 onnx（rapid_engine.model_paths）
        params.json           用户参数（config.PARAMS_FILE，首次运行就是这份）
        LICENSE / README.md / CHANGELOG.md

QML 例外：`ui/app.py:_qml_dir()` 取 `sys._MEIPASS/ui/qml`（onedir 里 `_MEIPASS`
就是 `_internal`），所以 `ui/qml` 用 `--add-data` 打进去，不旁挂。

用法（项目根目录）：
    python tools/build.py                 # 构建 + 冒烟（推荐）
    python tools/build.py --no-clean      # 复用上次的 build 缓存，快一些
    python tools/build.py --no-smoke      # 只构建
    python tools/build.py --windowed      # 不带控制台窗口（发版用，调试别用）

产物：
    _build/dist/大扫除小助手/             整个目录拷走即可运行

为什么不打 onefile：`config.BASE_DIR` 在 onefile 下会落到临时解包目录，参数、
日志、导出截图全写进临时目录、退出即丢。要让单文件可用得先给 BASE_DIR 换
一套「exe 同级」的解析规则，属于另一件事，本拍只做 onedir。
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

# 子进程（PyInstaller、被拉起的 exe）输出可能混有 GBK 字节，直接 print 会在
# 中文控制台上炸 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                               # noqa: BLE001 —— 老控制台
        pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "_build", "pack")
DIST = os.path.join(ROOT, "_build", "dist")
BUILD = os.path.join(WORK, "build")
SPEC = os.path.join(WORK, "spec")
ENTRY = os.path.join(ROOT, "main.py")
RELEASE = os.path.join(ROOT, "release", "大扫除小助手-source")

APP_NAME = "大扫除小助手"
APP_DIR = os.path.join(DIST, APP_NAME)
EXE = os.path.join(APP_DIR, APP_NAME + ".exe")
QML_DIR = os.path.join(ROOT, "ui", "qml")
MODEL_DIR = os.path.join(ROOT, "models", "rapid")
ADB_DIR = os.path.join(ROOT, "adb")

# 旁挂到 exe 旁边的资源：发布目录里有的优先用发布目录（README/CHANGELOG 只在
# 那边手工维护），否则退回主目录
SIDECARS = ("params.json", "LICENSE", "README.md", "CHANGELOG.md", "adb", "models/rapid")

# 与打出来的东西无关的大件：paddle 链（S3 起走 RapidOCR，默认引擎不再用它）、
# 科学计算栈与其它 GUI 框架。留着只会让目录膨胀几百 MB。
# 注意 shapely / skimage 不能砍：rapidocr 的模块级 import 里有 shapely，
# 砍了会在「OCR 预热」这一步报 `No module named 'shapely'`（自检抓到的）
EXCLUDES = ("paddle", "paddleocr", "paddlepaddle", "torch", "matplotlib",
            "pandas", "scipy", "tkinter", "IPython", "jupyter", "notebook",
            "PyQt5", "PyQt6", "PySide2", "pytest")

# 冒烟判据：`ui/app.py:run()` 载入 QML 之后必打这一行（flush=True）
SMOKE_MARK = "[qt] QML 载入"
SMOKE_TIMEOUT_S = 150

# Qt 自带的翻译：qtwebengine_locales 一个语言一个 .pak、每种 1MB 上下，
# 全语种加起来 35MB；界面文字全是 QML 里直接写的中文，用不到别国语言。
KEEP_LOCALES = ("en-US.pak", "zh-CN.pak")
KEEP_QM = ("qtbase_zh_CN.qm", "qt_zh_CN.qm")


def _sidecar_source(rel):
    """先找发布目录，再退回主目录。"""
    for base in (RELEASE, ROOT):
        path = os.path.join(base, rel.replace("/", os.sep))
        if os.path.exists(path):
            return path
    return None


def precheck():
    problems = []
    if not os.path.isfile(ENTRY):
        problems.append("缺少入口 %s" % ENTRY)
    if not os.path.isdir(QML_DIR):
        problems.append("缺少 QML 目录 %s" % QML_DIR)
    try:
        import PyInstaller                          # noqa: F401
    except ImportError:
        problems.append("PyInstaller 未安装（requirements-full.txt 里有 pyinstaller==6.18.0）")
    try:
        import PySide6                              # noqa: F401
    except ImportError:
        problems.append("PySide6 未安装")
    missing = [n for n in os.listdir(MODEL_DIR)
               if n.endswith(".onnx")] if os.path.isdir(MODEL_DIR) else []
    if len(missing) < 3:
        problems.append("models/rapid 里 onnx 不足三个：%s" % sorted(missing))
    for rel in SIDECARS:
        if _sidecar_source(rel) is None:
            problems.append("旁挂资源缺失：%s" % rel)
    if not os.path.isfile(os.path.join(ADB_DIR, "adb.exe")):
        problems.append("adb/adb.exe 不存在")
    return problems


def build(clean, windowed):
    def data(src, dest):
        return "%s%s%s" % (src, os.pathsep, dest)

    cmd = [sys.executable, "-m", "PyInstaller",
           "--noconfirm", "--onedir",
           "--name", APP_NAME,
           "--log-level", "WARN",
           "--distpath", DIST,
           "--workpath", BUILD,
           "--specpath", SPEC,
           # frozen 里 rapidocr 靠包元数据认版本，漏了会显示 unknown
           "--copy-metadata", "rapidocr-onnxruntime",
           "--copy-metadata", "onnxruntime",
           # QML 本体与组件：_qml_dir() 取 _MEIPASS/ui/qml
           "--add-data", data(QML_DIR, os.path.join("ui", "qml")),
           # rapidocr 的 config.yaml 不是自动收集的，漏了直接崩在构造
           "--add-data", data(os.path.join(_rapidocr_dir(), "config.yaml"),
                              "rapidocr_onnxruntime")]
    if clean:
        cmd.append("--clean")
    if windowed:
        cmd.append("--windowed")
    for name in EXCLUDES:
        cmd += ["--exclude-module", name]
    cmd.append(ENTRY)

    print("构建命令：\n  " + " ".join('"%s"' % c if " " in c else c for c in cmd))
    started = time.perf_counter()
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    elapsed = time.perf_counter() - started
    if proc.returncode != 0:
        print("构建失败（%.1fs）rc=%d" % (elapsed, proc.returncode))
        print((proc.stdout or "")[-3000:])
        print((proc.stderr or "")[-3000:])
        return None, elapsed
    # 警告里藏着「某个模块没找到」这类定时炸弹，打出来但不判失败
    warnings = [line for line in (proc.stderr or "").splitlines()
                if "WARNING" in line or "ERROR" in line]
    for line in warnings[:20]:
        print("  [构建告警] " + line)
    if not os.path.isfile(EXE):
        print("构建结束但找不到 %s" % EXE)
        return None, elapsed
    print("构建完成 %.1fs" % elapsed)
    return EXE, elapsed


def _rapidocr_dir():
    import rapidocr_onnxruntime
    return os.path.dirname(os.path.abspath(rapidocr_onnxruntime.__file__))


def lay_out_sidecars():
    """把 exe 同级资源摆到位（adb/、models/rapid/、params.json、两份文档）。"""
    for rel in SIDECARS:
        src = _sidecar_source(rel)
        dst = os.path.join(APP_DIR, rel.replace("/", os.sep))
        if os.path.isdir(src):
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
            print("  旁挂目录 %s" % rel)
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            print("  旁挂文件 %s" % rel)


def prune_runtime():
    """砍掉跑起来用不到的 Qt 翻译（约 40MB，占目录一成）。"""
    trans = os.path.join(APP_DIR, "_internal", "PySide6", "translations")
    if not os.path.isdir(trans):
        return
    freed = 0
    for cur, _dirs, files in os.walk(trans):
        for name in files:
            keep = name in KEEP_QM if cur == trans else name in KEEP_LOCALES
            if keep:
                continue
            path = os.path.join(cur, name)
            try:
                freed += os.path.getsize(path)
                os.remove(path)
            except OSError:
                pass
    print("  裁掉 Qt 翻译 %.1fMB（保留 %s / %s）"
          % (freed / 1048576, "/".join(KEEP_LOCALES), "/".join(KEEP_QM)))


def verify_layout():
    """只查「少了就一定跑不起来」的文件。"""
    checks = [EXE,
              os.path.join(APP_DIR, "_internal", "ui", "qml", "Main.qml"),
              os.path.join(APP_DIR, "_internal", "ui", "qml", "qmldir"),
              os.path.join(APP_DIR, "adb", "adb.exe"),
              os.path.join(APP_DIR, "adb", "scrcpy.exe"),
              os.path.join(APP_DIR, "models", "rapid", "ch_PP-OCRv4_det_infer.onnx"),
              os.path.join(APP_DIR, "params.json")]
    missing = [p for p in checks if not os.path.exists(p)]
    webengine = [name for name in ("QtWebEngineProcess.exe",)
                 if not _find_under(os.path.join(APP_DIR, "_internal"), name)]
    for path in missing:
        print("  [缺失] %s" % os.path.relpath(path, APP_DIR))
    for name in webengine:
        print("  [缺失] 找不到 %s（内置浏览器会退化成“未接入”）" % name)
    if missing or webengine:
        return False
    print("  目录结构齐全（含 QtWebEngineProcess.exe）")
    return True


def _find_under(base, name):
    for cur, _dirs, files in os.walk(base):
        if name in files:
            return os.path.join(cur, name)
    return None


def dir_size(path):
    total = 0
    for cur, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(cur, name))
            except OSError:
                pass
    return total


def smoke_self_check():
    """第一关：`--self-check` 无界面自检（adb / OCR 模型 / 内置浏览器）。

    比截 GUI 输出可靠：这三样都在冻结环境里真跑一遍，退出码 0 才算过；
    OCR 能加载就说明 `models/rapid` 确实跟着 exe 走了。
    """
    print("  [1/2] 环境自检：%s --self-check" % os.path.basename(EXE))
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    started = time.perf_counter()
    try:
        proc = subprocess.run([EXE, "--self-check"], cwd=APP_DIR,
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=SMOKE_TIMEOUT_S, env=env)
    except subprocess.TimeoutExpired:
        print("  自检超时（%ds）" % SMOKE_TIMEOUT_S)
        return False
    elapsed = time.perf_counter() - started
    for line in (proc.stdout or "").strip().splitlines():
        print("  | " + line)
    if proc.returncode != 0:
        for line in [l for l in (proc.stderr or "").splitlines() if l.strip()][-5:]:
            print("  | [stderr] " + line)
        print("  自检没过（rc=%d，%.1fs）" % (proc.returncode, elapsed))
        return False
    print("  自检通过 %.1fs" % elapsed)
    return True


def smoke_gui():
    """第二关：拉起窗口，等 `[qt] QML 载入`，再整棵进程树结束掉。

    QML 解析失败时 `run()` 直接 `return 1`，这一行永远不会出现；窗口起得来
    说明 QML 组件、Theme 单例、资源目录在冻结环境里都找得到。
    """
    out_path = os.path.join(WORK, "smoke_stdout.txt")
    os.makedirs(WORK, exist_ok=True)
    started = time.perf_counter()
    print("  [2/2] 启动窗口：%s" % EXE)
    with open(out_path, "w", encoding="utf-8", errors="replace") as out:
        # 重定向到文件时 print 是块缓冲，`taskkill` 一杀缓冲就没了
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        proc = subprocess.Popen([EXE], cwd=APP_DIR, stdout=out,
                                stderr=subprocess.STDOUT, env=env)
        hit = None
        early_exit = None
        while time.perf_counter() - started < SMOKE_TIMEOUT_S:
            if proc.poll() is not None:
                early_exit = proc.returncode
                break
            try:
                with open(out_path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                text = ""
            if SMOKE_MARK in text:
                hit = time.perf_counter() - started
                break
            time.sleep(0.5)
        if proc.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            print("  [警告] 进程没能结束：pid=%d" % proc.pid)

    try:
        with open(out_path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        text = ""
    for line in [l for l in text.splitlines() if l.strip()][:20]:
        print("  | " + line)
    if hit is None:
        if early_exit is not None:
            print("  进程在 %.1fs 自己退了（rc=%s），没等到「%s」"
                  % (time.perf_counter() - started, early_exit, SMOKE_MARK))
        else:
            print("  等了 %ds 没等到「%s」" % (SMOKE_TIMEOUT_S, SMOKE_MARK))
        return False
    print("  QML 载入 +%.1fs" % hit)
    return True


def smoke():
    """两关都过才算冒烟通过：环境（无界面）→ 窗口（QML）。"""
    ok_env = smoke_self_check()
    ok_gui = smoke_gui()
    return ok_env and ok_gui


def main():
    parser = argparse.ArgumentParser(description="整应用 onedir 打包")
    parser.add_argument("--no-clean", action="store_true", help="不清理 build 缓存")
    parser.add_argument("--no-smoke", action="store_true", help="只构建不冒烟")
    parser.add_argument("--smoke-only", action="store_true",
                        help="不重新构建，只对现有产物跑冒烟")
    parser.add_argument("--windowed", action="store_true",
                        help="不带控制台窗口（发版用；调试时别加，看不到 stdout）")
    args = parser.parse_args()

    if args.smoke_only:
        if not os.path.isfile(EXE):
            print("没有现成产物：%s" % EXE)
            return 1
        print("启动冒烟（cwd=%s）：" % APP_DIR)
        smoke_ok = smoke()
        print("\n结论：%s" % ("通过" if smoke_ok else "未通过"))
        return 0 if smoke_ok else 2

    problems = precheck()
    if problems:
        for text in problems:
            print("前置检查失败：" + text)
        return 1

    exe, build_s = build(not args.no_clean, args.windowed)
    if not exe:
        return 1

    print("\n旁挂资源：")
    lay_out_sidecars()
    print("\n裁剪：")
    prune_runtime()
    print("\n目录自检：")
    layout_ok = verify_layout()
    total_mb = dir_size(APP_DIR) / 1048576
    exe_mb = os.path.getsize(EXE) / 1048576
    print("  体积：目录 %.1fMB（exe 本体 %.1fMB）" % (total_mb, exe_mb))
    if not layout_ok:
        return 1
    if args.no_smoke:
        return 0
    if args.windowed:
        print("\n冒烟跳过：--windowed 没有 stdout，看不到「QML 载入」那行")
        return 0

    print("\n启动冒烟（cwd=%s）：" % APP_DIR)
    smoke_ok = smoke()
    print("\n结论：%s　构建 %.1fs　目录 %.1fMB　产物 %s"
          % ("通过" if smoke_ok else "未通过", build_s, total_mb, APP_DIR))
    return 0 if smoke_ok else 2


if __name__ == "__main__":
    sys.exit(main())
