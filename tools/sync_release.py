# -*- coding: utf-8 -*-
"""发布目录同步：把源码白名单文件同步到 release/大扫除小助手-source。

release 里的是「官方推送到 Git 的源码」，与主目录靠手工复制，极易漏文件
（漏一个就是用户双击即崩）。本脚本做五件事：

1. 按白名单逐文件同步（含 core/ 这类包目录），并输出「已同步 / 内容一致」；
2. 对同步后的 .py 做语法编译校验（不落 __pycache__ 到发布目录）；
3. 校验 README 标题与 CHANGELOG.md 里的版本号都与 config.APP_VERSION 一致；
4. 报告发布目录里多出来的文件（只提示，不删除）；
5. --git-mirror 时，把「发布目录 + docs/tests/tools」镜像到 git 工作区。
   发布目录决定用户拿到什么；docs/tests/tools 只为让 git 侧保存完整工作树，
   因此不进发布目录。目标目录已有文件不会被删除。

用法：
    python tools/sync_release.py            # 同步 + 校验
    python tools/sync_release.py --check    # 只检查不写入（发布前自检）
    python tools/sync_release.py --include-adb   # 额外同步 adb/ 二进制
    python tools/sync_release.py --git-mirror D:\Code\Git_Repo\spring-cleaning-helper
"""

import argparse
import hashlib
import os
import py_compile
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELEASE = os.path.join(ROOT, "release", "大扫除小助手-source")

# 参与发布的源码与依赖清单（新增模块必须加到这里，否则不会被同步）
SOURCE_FILES = (
    "main.py",
    "app_state.py",
    "layout_profile.py",
    "ocr_engine.py",
    "config.py",
    "adb_service.py",
    "quiz_parser.py",
    "image_clean.py",
    "requirements.txt",
    "requirements-full.txt",
    "LICENSE",
    # OCR 模型：随发布与镜像入仓（共 ~16MB），GitHub Actions 云构建需要它们
    "models/rapid/ch_PP-OCRv4_det_infer.onnx",
    "models/rapid/ch_PP-OCRv4_rec_infer.onnx",
    "models/rapid/ch_ppocr_mobile_v2.0_cls_infer.onnx",
)
# 参与发布的包目录（新增包必须加到这里），按 SYNC_EXTS 递归同步
# ui/ 于 V4 S5.1 纳入：里面的 .qml 是界面本体，漏同步就是双击即白窗
SOURCE_DIRS = ("core", "ui")
SYNC_EXTS = (".py", ".json", ".md", ".qml")
# 无扩展名但要同步的文件：qmldir 是 QML 模块清单（S5.2 起声明 Theme 单例），
# 漏了它 Theme.* 全部解析失败，界面直接白窗
SYNC_NAMES = ("qmldir",)
# 只镜像到 git 工作区、不进入用户发布目录的开发资产
MIRROR_DIRS = ("docs", "tests", "tools")
# 发布目录里手工维护、不参与同步的文件
# params.example.json 是默认参数模板（CI 构建前复制为 params.json；params.json 本身被 gitignore）
RELEASE_ONLY = ("README.md", "CHANGELOG.md", ".gitignore", "params.example.json")
# 发布目录里允许存在、也不需要提示的产物
IGNORED_EXTRA = ("__pycache__", "logs", "params.json")
ADB_DIR = "adb"
ADB_REQUIRED = ("adb.exe", "scrcpy.exe", "scrcpy-server",
                "AdbWinApi.dll", "AdbWinUsbApi.dll")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_version():
    """从 config.py 读取 APP_VERSION（不 import，避免任何副作用）。"""
    path = os.path.join(ROOT, "config.py")
    with open(path, encoding="utf-8") as f:
        m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', f.read())
    return m.group(1) if m else None


def iter_dir_files(base, exts, names=()):
    """递归产出 (绝对路径, 相对 base 的 posix 路径)，跳过 __pycache__。

    `names` 是“无扩展名但必须同步”的文件名白名单（如 qmldir）。
    """
    for cur, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(files):
            if exts and not name.endswith(exts) and name not in names:
                continue
            full = os.path.join(cur, name)
            yield full, os.path.relpath(full, base).replace("\\", "/")


def collect_targets():
    """白名单文件 + 包目录展开，返回 [(源绝对路径, 发布目录内相对路径)]。"""
    targets = [(os.path.join(ROOT, name), name) for name in SOURCE_FILES]
    for dirname in SOURCE_DIRS:
        base = os.path.join(ROOT, dirname)
        if not os.path.isdir(base):
            continue
        for full, rel in iter_dir_files(base, SYNC_EXTS, SYNC_NAMES):
            targets.append((full, f"{dirname}/{rel}"))
    return targets


def sync_files(check, targets):
    """同步白名单文件，返回 (问题数, 同步数)。"""
    problems = 0
    copied = 0
    for src, rel in targets:
        dst = os.path.join(RELEASE, rel)
        if not os.path.isfile(src):
            print(f"  [缺失] 源文件不存在：{rel}")
            problems += 1
            continue
        if os.path.isfile(dst) and sha256(src) == sha256(dst):
            print(f"  [一致] {rel}")
            continue
        if check:
            print(f"  [待同步] {rel}")
            problems += 1
            continue
        parent = os.path.dirname(dst)
        if parent:
            os.makedirs(parent, exist_ok=True)
        shutil.copy2(src, dst)
        print(f"  [同步] {rel}")
        copied += 1
    return problems, copied


def compile_check(targets):
    """语法编译校验；cfile 指向临时目录，避免在发布目录留下 __pycache__。"""
    problems = 0
    with tempfile.TemporaryDirectory() as tmp:
        for rel in (r for _, r in targets if r.endswith(".py")):
            path = os.path.join(RELEASE, rel)
            if not os.path.isfile(path):
                continue
            cfile = os.path.join(tmp, rel.replace("/", "_") + "c")
            try:
                py_compile.compile(path, cfile=cfile, doraise=True)
            except py_compile.PyCompileError as e:
                print(f"  [编译失败] {rel}: {e}")
                problems += 1
    if not problems:
        print("  [通过] 全部 .py 语法编译正常")
    return problems


def mirror_to_git(dest, check):
    """把发布目录 + docs/tests/tools 镜像到 git 工作区（不删除目标端旧文件）。"""
    if not os.path.isdir(dest):
        print(f"  [错误] git 工作区不存在：{dest}")
        return 1
    pairs = list(iter_dir_files(RELEASE, None))
    for dirname in MIRROR_DIRS:
        base = os.path.join(ROOT, dirname)
        if os.path.isdir(base):
            pairs += [(full, f"{dirname}/{rel}")
                      for full, rel in iter_dir_files(base, None)]
    copied = 0
    for src, rel in pairs:
        dst = os.path.join(dest, rel.replace("/", os.sep))
        if os.path.isfile(dst) and sha256(src) == sha256(dst):
            continue
        if check:
            print(f"  [待镜像] {rel}")
            copied += 1
            continue
        parent = os.path.dirname(dst)
        if parent:
            os.makedirs(parent, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1
    print(f"  [{'检查' if check else '镜像'}] 有变化的文件 {copied} 个 → {dest}")
    return 0


def check_readme_version(version):
    path = os.path.join(RELEASE, "README.md")
    if not os.path.isfile(path) or not version:
        return 0
    with open(path, encoding="utf-8") as f:
        first = f.readline().strip()
    if version in first:
        print(f"  [一致] README 标题：{first}")
        return 0
    print(f"  [不一致] README 标题为「{first}」，config.APP_VERSION 为「{version}」")
    return 1


def check_changelog_version(version):
    """CHANGELOG.md 里应当能找到当前版本号，防止升版本时漏写条目。"""
    path = os.path.join(RELEASE, "CHANGELOG.md")
    if not os.path.isfile(path) or not version:
        return 0
    m = re.search(r"V\d+(?:\.\d+)*", version)
    tag = m.group(0) if m else version
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if re.search(rf"^#+\s*{re.escape(tag)}\b", text, re.M):
        print(f"  [一致] CHANGELOG 含 {tag} 条目")
        return 0
    print(f"  [不一致] CHANGELOG.md 缺少 {tag} 条目")
    return 1


def check_adb(include_adb):
    src_dir = os.path.join(ROOT, ADB_DIR)
    dst_dir = os.path.join(RELEASE, ADB_DIR)
    problems = 0
    if include_adb and os.path.isdir(src_dir):
        os.makedirs(dst_dir, exist_ok=True)
        for name in os.listdir(src_dir):
            src = os.path.join(src_dir, name)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(dst_dir, name))
        print(f"  [同步] adb/ 共 {len(os.listdir(src_dir))} 个文件")
    missing = [n for n in ADB_REQUIRED
               if not os.path.isfile(os.path.join(dst_dir, n))]
    if missing:
        print(f"  [缺失] 发布目录 adb/ 缺少：{', '.join(missing)}")
        problems += 1
    else:
        print("  [通过] adb/ 必需文件齐全")
    return problems


def report_extra():
    """发布目录里不在白名单内的文件（仅提示，不删除）。"""
    # SOURCE_FILES 可能带子目录（如 models/rapid/*.onnx），按顶层名算已纳管目录
    allowed = set(RELEASE_ONLY) | set(SOURCE_DIRS) | {ADB_DIR} \
        | {rel.split("/", 1)[0] for rel in SOURCE_FILES}
    extra = sorted(n for n in os.listdir(RELEASE)
                   if n not in allowed and n not in IGNORED_EXTRA)
    for name in extra:
        print(f"  [提示] 发布目录存在未纳管文件：{name}")
    return 0


def main():
    parser = argparse.ArgumentParser(description="同步发布目录并自检")
    parser.add_argument("--check", action="store_true",
                        help="只检查不写入")
    parser.add_argument("--include-adb", action="store_true",
                        help="同时同步 adb/ 二进制")
    parser.add_argument("--git-mirror", metavar="PATH", default=None,
                        help="额外把发布目录与 docs/tests/tools 镜像到 git 工作区")
    args = parser.parse_args()

    if not os.path.isdir(RELEASE):
        print(f"发布目录不存在：{RELEASE}")
        return 1

    version = read_version()
    print(f"APP_VERSION = {version}")
    print(f"发布目录：{RELEASE}")
    print(f"模式：{'检查' if args.check else '同步'}\n")

    targets = collect_targets()

    print("[1/6] 源码与依赖清单")
    problems, copied = sync_files(args.check, targets)

    print("\n[2/6] 语法编译校验")
    if args.check:
        print("  [跳过] 检查模式下不做编译校验")
    else:
        problems += compile_check(targets)

    print("\n[3/6] 版本号一致性")
    problems += check_readme_version(version)
    problems += check_changelog_version(version)

    print("\n[4/6] adb 驱动")
    if args.check:
        problems += check_adb(False)
    else:
        problems += check_adb(args.include_adb)

    print("\n[5/6] 未纳管文件提示")
    report_extra()

    if args.git_mirror:
        print("\n[6/6] 镜像到 git 工作区")
        if args.check:
            print("  [跳过] 检查模式下不镜像")
        else:
            problems += mirror_to_git(args.git_mirror, args.check)

    print()
    if problems:
        print(f"自检未通过：{problems} 个问题需要处理。")
        return 1
    print(f"自检通过（本次同步 {copied} 个文件）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
