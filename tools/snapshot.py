# -*- coding: utf-8 -*-
"""源码快照：把当前工作区源码打成 _snapshots/<标签>.zip，用于回退。

设计约定（重要）：
- 快照只增不删。同名已存在时直接报错退出，绝不覆盖历史备份；
  要重做同一阶段请换一个标签（例如 v4-s2-export-b）。
- 只收录源码与清单，不含环境与素材：
  排除 .venv / adb / release / screenshots / screenPNG / logs / __pycache__
        .idea / .qoder / _snapshots。
- 压缩包内附 SNAPSHOT_INFO.txt，记录标签、时间、版本号与文件清单，
  单独解压出来也能知道这是哪一步的代码。

用法：
    python tools/snapshot.py --list              # 列出已有快照
    python tools/snapshot.py v4-s0-baseline      # 生成快照
"""

import argparse
import hashlib
import os
import re
import sys
import zipfile
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP_DIR = os.path.join(ROOT, "_snapshots")

# 不参与快照的目录（按顶层名匹配，大小写不敏感）
# models/ 是 15MB 的 onnx 二进制（可从 rapidocr wheel 重新拷出），_build/ 是 PyInstaller
# 中间产物与 86MB 的 onefile exe；两者都不能进快照，否则每步备份都在背几十 MB 包袱。
# 任何 .venv*（含改名留档的旧环境 .venv-v3.4-backup）也一律排除。
EXCLUDE_DIRS = {".venv", "adb", "release", "screenshots", "screenpng", "logs",
                "__pycache__", ".idea", ".qoder", "_snapshots", ".git",
                "node_modules", "models", "_build", "dist", "build"}
# 不参与快照的文件后缀
EXCLUDE_SUFFIX = (".pyc", ".pyo", ".zip", ".log")


def _skip_dir(name):
    low = name.lower()
    return low in EXCLUDE_DIRS or low.startswith(".venv")


def read_version():
    """从 config.py 读取 APP_VERSION（不 import，避免任何副作用）。"""
    path = os.path.join(ROOT, "config.py")
    if not os.path.isfile(path):
        return "unknown"
    with open(path, encoding="utf-8") as f:
        m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', f.read())
    return m.group(1) if m else "unknown"


def iter_files():
    """按稳定顺序产出 (绝对路径, 包内相对路径)。"""
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(d for d in dirs if not _skip_dir(d))
        for name in sorted(files):
            if name.lower().endswith(EXCLUDE_SUFFIX):
                continue
            full = os.path.join(base, name)
            rel = os.path.relpath(full, ROOT).replace("\\", "/")
            yield full, rel


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def list_snapshots():
    if not os.path.isdir(SNAP_DIR):
        print("尚无快照目录。")
        return 0
    names = sorted(n for n in os.listdir(SNAP_DIR) if n.endswith(".zip"))
    if not names:
        print("尚无快照。")
        return 0
    print(f"快照目录：{SNAP_DIR}\n")
    for name in names:
        path = os.path.join(SNAP_DIR, name)
        size = os.path.getsize(path) / 1024.0
        stamp = datetime.fromtimestamp(os.path.getmtime(path))
        print(f"  {name:<34} {size:8.1f} KB   {stamp:%Y-%m-%d %H:%M}")
    print(f"\n共 {len(names)} 个快照（只增不删）。")
    return 0


def make_snapshot(label):
    if not re.fullmatch(r"[0-9A-Za-z._-]+", label):
        print(f"标签只允许字母数字与 . _ -：{label}")
        return 1
    os.makedirs(SNAP_DIR, exist_ok=True)
    out = os.path.join(SNAP_DIR, f"{label}.zip")
    if os.path.exists(out):
        print(f"快照已存在，拒绝覆盖：{out}")
        print("如需重做本阶段，请换一个标签（例如追加 -b）。")
        return 1

    files = list(iter_files())
    version = read_version()
    info = [f"label: {label}",
            f"app_version: {version}",
            f"created_at: {datetime.now():%Y-%m-%d %H:%M:%S}",
            f"root: {ROOT}",
            f"files: {len(files)}",
            ""]
    total = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for full, rel in files:
            z.write(full, rel)
            total += os.path.getsize(full)
        manifest = [f"{sha256(full)}  {rel}" for full, rel in files]
        z.writestr("SNAPSHOT_INFO.txt",
                   "\n".join(info + manifest) + "\n")
    print(f"快照已生成：{out}")
    print(f"  标签      {label}")
    print(f"  版本      {version}")
    print(f"  文件      {len(files)} 个（原始 {total / 1024.0:.1f} KB"
          f" → 压缩 {os.path.getsize(out) / 1024.0:.1f} KB）")
    print(f"  sha256    {sha256(out)}")
    return 0


def main():
    parser = argparse.ArgumentParser(description="生成或列出源码快照")
    parser.add_argument("label", nargs="?", help="快照标签，如 v4-s0-baseline")
    parser.add_argument("--list", action="store_true", help="列出已有快照")
    args = parser.parse_args()
    if args.list:
        return list_snapshots()
    if not args.label:
        parser.print_help()
        return 1
    return make_snapshot(args.label)


if __name__ == "__main__":
    sys.exit(main())
