# V4.0 发版文档草稿（已执行，2026-12-18 发布 v4.0.0）

> 配套清单见 [RELEASE_V4_CHECKLIST.md](RELEASE_V4_CHECKLIST.md)。
> 这里是可以直接复制/粘贴的文本草稿：版本号、依赖清单、README、CHANGELOG、Release Notes、sync_release 改动点、GitHub Actions workflow。
> paddle 去留已拍板为方案 1（删 paddle），本文 §2、§4、§6、§7、§9 已按此口径更新；剩余待确认项见 §9。
> 2026-12-18：已按本稿落盘并发布 v4.0.0，执行记录见清单 §7。实际落地的 workflow 把 zip 资产名改为 ASCII（`spring-cleaning-helper-$tag-win64.zip`），因为 GitHub Release 会剥离资产名中的非 ASCII 字符（zip 内目录仍是「大扫除小助手」）。

---

## §1. `config.py` 版本号

`d:\Code\Python\spring-cleaning-helper\config.py` 第 24 行：

```python
# 改前
APP_VERSION = "大扫除小助手 V3.4"

# 改后
APP_VERSION = "大扫除小助手 V4.0"
```

说明：
- `sync_release.py:check_readme_version` 要求 `release\大扫除小助手-source\README.md` 第一行包含 `APP_VERSION` 全文 → README 首行写 `# 欢迎使用 大扫除小助手 V4.0`。
- `sync_release.py:check_changelog_version` 用 `re.search(r"V\d+(?:\.\d+)*", version)` 取到 `V4.0`，要求 `CHANGELOG.md` 有 `^#+\s*V4\.0\b` 的条目 → 写 `## V4.0`。
- `params.json` 的 `app_version` 由 `ui/params_model.py` 运行时写回，不用手改（且它被 gitignore）。

---

## §2. 依赖清单草稿

### 2.1 `requirements.txt`（直接依赖）——方案 1（已拍板：删 paddle；2026-12-18 已落盘）

```text
# 直接依赖（本项目代码实际 import 的包），版本为开发验证环境
# V4.0：OCR 只用 RapidOCR（rapidocr-onnxruntime + onnxruntime）；
#       PaddleOCR 无法打包成 exe，已移除（旧 params 里的 paddle 自动回落 rapid）
# V4 S5：Qt/QML 外壳；装的是带 Addons 的完整包（内置浏览器要其中的 Qt WebEngine）
# V4 S2：判分导出 xlsx 用 openpyxl
# AI 外部窗口模式仍需 mss / pyautogui / pyperclip（core/aibridge.py、core/codeblock.py）
rapidocr-onnxruntime==1.4.4
onnxruntime==1.19.2
numpy==1.23.5
Pillow==11.3.0
mss==10.1.0
pyautogui==0.9.54
pyperclip==1.11.0
openpyxl==3.1.5     # 判分结果导出 xlsx
PySide6==6.8.3      # V4 S5：Qt/QML 外壳；含 Qt WebEngine（内置浏览器）
```

> 与 V3.4 相比：`paddleocr`、`paddlepaddle` 两行已删除，并新增 `rapidocr-onnxruntime==1.4.4`、`onnxruntime==1.19.2`（`keyboard` 已在 S21 删除，不列）。
> `opencv-python-headless==4.8.0.74` 是 rapidocr 的传递依赖，产品代码不直接 import，因此不放进直接依赖，留在 full 里。
> 配套改动已落盘：删除 `core/ocr/paddle_engine.py`，`core/ocr/__init__.py` 只留 `rapid`（`ENGINES=("rapid",)`，旧配置 `ocr_engine: "paddle"` 自动回落 rapid），`config.py` 删掉 Paddle 环境变量与 `MODEL_DIR`，`ocr_engine.py` / `base.py` / `rapid_engine.py` / `tools/check_gold.py` 清掉 Paddle 字样与选项，`tests/test_ocr_provider.py` 删 `PaddleEngineTest` 并改断言。全量 **1220 tests OK**，金标 `check_gold.py rapid` 字母 8/8、题干相似度 1.000。

### 2.2 `requirements-full.txt`（全量快照）

因为 `requirements-full.txt` 要用在干净环境 / CI 里，而开发 `.venv` 仍装着 paddle 及其依赖，不能直接 `pip freeze`。**必须在干净的 Python 3.9 venv 里重生成**：

```powershell
py -3.9 -m venv _build\cleanvenv
_build\cleanvenv\Scripts\python.exe -m pip install -U pip
_build\cleanvenv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller==6.18.0
_build\cleanvenv\Scripts\python.exe -m pip freeze > requirements-full.txt
```

说明：
- 生成的 full 里应含 `pyinstaller==6.18.0`、`pyinstaller-hooks-contrib==2026.0`（供 `tools/build.py` 使用）与 `opencv-python-headless`、`PyYAML` 等传递依赖；**不应再出现** `paddleocr` / `paddlepaddle` / `paddlex` 等任何 paddle 链。
- 文件头换成一行注释说明生成方式与 Python 版本（如 `# V4.0 全量环境快照（Python 3.9，由干净 venv 依据 requirements.txt + pyinstaller 生成）`）。
- 生成后核对：`grep -i paddle requirements-full.txt` 无输出。

---

## §3. `release/大扫除小助手-source/params.example.json`（新建）

> 用途：入仓给 GitHub Actions / 新用户源码运行当默认参数模板；CI 构建前复制为 `params.json`（`build.py` 的 `SIDECARS` 必需）。
> 内容取当前 `params.json` 去掉 `ui_window`（窗口几何是每台机器自己的）并把 `app_version` 写成 V4.0。当前 `params.json` 里没有隐私字段。

```json
{
    "app_version": "大扫除小助手 V4.0",
    "prompt": "请给出答案。单选给出一个大写字母选项；多选选项间用逗号隔开：",
    "essay_prompt": "这是简答题，请直接用不超过50个字作答：只输出答案本身，不要解释、不要分点、不要写“答：”。\n题目：",
    "delay_ai_wait_ms": 15000,
    "delay_click_response_ms": 2000,
    "delay_step_ms": 300,
    "delay_scroll_settle_ms": 2000,
    "delay_auto": true,
    "question_limit": 10,
    "question_limit_enabled": false,
    "reconnect_timeout_min": 10,
    "save_session_records": true,
    "save_result_screens": true,
    "save_question_screens": true,
    "auto_scroll_bottom": true,
    "ai_site": "doubao",
    "ai_mode": "browser",
    "browser_hidden_during_run": true,
    "supermode": {
        "enabled": true,
        "package": "com.jnbank.jnsg",
        "steps": [
            {
                "find": "学习强行"
            },
            {
                "find": "信息技术部"
            },
            {
                "find": "我的任务"
            }
        ],
        "data_source": "cdp",
        "expand_depth": 2,
        "max_refresh": 3,
        "subjects": "[重点业务][科技法规][研发陪练](LINUX|JAVA|SQL)",
        "essay_subjects": "[风险传导]"
    },
    "ui_theme": "light",
    "window_topmost": false,
    "preview_visible": false,
    "ocr_engine": "rapid",
    "ocr_engine_options": {
        "use_cls": false,
        "upscale": 1
    },
    "scrcpy_options": [
        "stay_awake",
        "screen_off",
        "high_fps",
        "high_bitrate"
    ]
}
```

---

## §4. `release/大扫除小助手-source/README.md`（V4.0 草稿，整篇替换）

````markdown
# 欢迎使用 大扫除小助手 V4.0

针对安卓手机答题 APP 的自动刷题工具：RapidOCR 本地识别题目与选项 → 自动交给 AI 作答（默认内置浏览器，也可用外部 AI 窗口）→ adb 自动点击选项 → 自动提交并流转下一题，全程无需手动操作。V4.0 支持超能模式（自动进入任务列表、按科目挑卡、换科换卡、含简答题）、设备掉线自愈与判分结果导出（Markdown / Excel）。

## 环境搭建

- **Python**: 建议新建 Python 3.9 虚拟环境
```cmd
pip install -r requirements.txt
```
`requirements.txt` 是直接依赖（固定版本），`requirements-full.txt` 是全量环境快照（精确复现用）。OCR 使用 RapidOCR（ONNX Runtime），识别模型已内置在 `models/rapid/`（三个 onnx），**无需首次联网下载模型**；V4.0 已移除无法打包的 PaddleOCR，旧 `params.json` 里残留的 `ocr_engine: "paddle"` 会自动回落到 rapid，无需改配置。
- **驱动**: adb 与 scrcpy 已内置在 `adb/` 目录，无需额外下载；如需升级或更换版本，替换 `adb/` 下的 `adb.exe`、`scrcpy.exe` 及配套 dll 即可（`scrcpy-server` 需与 scrcpy 版本一致）。
- **手机端**: 打开开发者模式与 USB 调试，如有"安全设置（允许模拟点击）"选项，一并打开。建议开启勿扰模式，防止微信等 APP 通知弹窗干扰识别。

## 快速开始

```cmd
python main.py
```

程序启动后进入 Qt/QML 界面（默认浅色主题，共 5 套配色可切换），左侧导航分五页：

1. **设备页**：手机 USB 连接电脑后，点刷新设备列表 → 选择设备 → 连接；右侧预览栏实时显示手机画面与识别叠加层。连接前可勾选附加设置（禁用锁屏、关闭手机屏幕、最低亮度、高帧率 60fps、高码率 16M、720p 分辨率）。
2. **AI 网页页**：内置浏览器（Qt WebEngine）中登录 AI 站点（如豆包、文心一言等）。默认 AI 答案来源为「内置浏览器」，不需要手工框选 AI 区域即可作答；也可以在设置页把「AI 答案来源」切到「外部 AI 窗口」。
3. **答题页**：设置答题数量与范围后点【启动全自动任务】。运行中可用窗口内 Esc 或【紧急停止】按钮安全停止，日志会记录停止来源。勾选「保存每题判分截图」等开关可保存取证图。
4. **日志页**：实时显示运行日志，同时按次落盘到 `logs/run_YYYYMMDD_HHMMSS.log`。
5. **设置页**：主题、延时、Prompt、AI 站点、OCR 参数、超能模式（自动挑卡 / 换科目 / 简答题科目）等，修改后自动写回 `params.json`。

> 使用「外部 AI 窗口」模式时，仍需先在答题页点「一键顺序标定」，依次框选 AI 回答区、点选输入框与发送键；标定结果只保存在内存中。请把外部 AI 网页与本程序窗口并排放置在前台，运行期间不要遮挡。

## 运行产物

- 判分记录与截图：`screenshots/<启动时间>/`（Markdown 与 Excel/xlsx）
- 运行日志：`logs/run_*.log`
- 程序参数：程序目录的 `params.json`
- 内置浏览器登录态：`%LOCALAPPDATA%\CleanHelper\webprofile`

## 使用打包版（exe）

打包版为 onedir 目录，解压后整个目录拷走即可运行，**不要只单独复制 exe**：

- `大扫除小助手.exe` 与同级的 `adb/`、`models/rapid/`、`params.json` 必须放在一起。
- 环境自检（无界面）：`大扫除小助手.exe --self-check`，检查 adb、OCR 模型与内置浏览器组件，退出码 0 即通过。
- 首次运行会在程序目录写入 `params.json` 与 `logs/`。

## 版本变更

- 完整变更记录见 [CHANGELOG.md](CHANGELOG.md)
- V4.0：Qt/QML 全新界面、RapidOCR、内置浏览器 AI 答题、超能模式、断线自愈、判分导出
- V3.4：三列布局重做、四套配色、自绘圆角控件
````

---

## §5. `release/大扫除小助手-source/CHANGELOG.md` 的 V4.0 节（插在 `## V3.4` 上方）

```markdown
## V4.0

界面与内核全面升级。界面从 Tk 换为 Qt 6 / QML：设备、AI 网页、答题、日志、设置五页加右侧实时预览画布，默认浅色主题并提供 4 套深色配色；OCR 从 PaddleOCR 换为 RapidOCR（ONNX Runtime），模型内置随程序发布、启动更快且无需联网下载；新增内置浏览器 AI 答题（Qt WebEngine，适配常用 AI 站点，默认无需标定，同时保留外部窗口模式），支持代码块题自动点「复制」取原文与题干清洗；新增超能模式（自动进任务列表、按科目挑卡、CDP 读题、自动换科换卡，支持简答题）与断线自愈（设备离线自动暂停重连，恢复后从当前题继续）；新增判分结果导出 Markdown / Excel 与判分页答案解析读取。修复插屏广告关闭键在部分机型（如 K80）漏检、简答题遇服务端「服务出错，请重试」时自动点重试按钮（最多 3 次）；停止入口收敛为窗口内 Esc 与紧急停止按钮并记录来源；运行日志按次落盘 `logs/run_*.log`；预览抓帧失败自动退避重试；scrcpy 多窗口启动跨进程去重；ocr 模型与答题解析多项稳定性修复。打包改为 `tools/build.py`（PyInstaller onedir），`--self-check` 可无界面自检 adb / OCR 模型 / 内置浏览器。
```

---

## §6. `release/notes/v4.0.0.md`（新建，GitHub Release 文本）

```markdown
## v4.0.0

### Highlights

#### 全新 Qt / QML 界面

界面从 Tk 换成 Qt 6 / QML：设备、AI 网页、答题、日志、设置五页，右侧常驻手机实时预览画布（带识别框与选项槽位叠加）；默认浅色主题，可切换 4 套深色配色；支持框选标定与窗口几何/置顶记忆。

#### RapidOCR 取代 PaddleOCR

本地 OCR 改用 RapidOCR（ONNX Runtime），模型内置在 `models/rapid/`，启动与预热约 0.5 秒，无需首次联网下载；V4.0 已移除无法打包成 exe 的 PaddleOCR，旧配置里的 `ocr_engine: "paddle"` 会自动回落 rapid。

#### 内置浏览器直接答题

内置 Qt WebEngine 浏览器打开 AI 站点（豆包、文心一言等 8 站适配），默认 `ai_mode=browser` 下无需框选或切换窗口即可自动提问、读答案；也保留外部 AI 窗口模式。

#### 超能模式与断线自愈

超能模式自动进入任务列表、按科目挑卡、仪表盘定位与 CDP 读题，自动换科换卡并支持简答题；设备掉线时任务暂停并自动重连，恢复后从当前题继续，已选答案不重复点。

#### 判分导出与稳定性修复

判分结果导出 Markdown / Excel 并读取判分页正确答案；修复插屏广告关闭键按半径识别（兼容不同分辨率机型）、简答题服务端「服务出错，请重试」自动点重试按钮；停止入口收敛为窗口内 Esc 与紧急停止并记录来源，运行日志落盘 `logs/run_*.log`。

<details>
<summary><b>English</b></summary>

#### New Qt / QML Interface

The Tk shell is replaced by Qt 6 / QML with five pages (Device, AI Web, Quiz, Log, Settings) and a live device preview canvas with recognition overlays on the right. Light theme is the default, with four dark themes available; window geometry and pin state are remembered.

#### RapidOCR Replaces PaddleOCR

Local OCR now uses RapidOCR (ONNX Runtime) with bundled models under `models/rapid/`, starting in ~0.5 s with no first-run download. PaddleOCR — which could not be packaged into an exe — has been removed in V4.0; a legacy `ocr_engine: "paddle"` value falls back to rapid automatically.

#### Built-in Browser Answering

A built-in Qt WebEngine browser opens AI sites (adapters for 8 sites including Doubao and Wenxin Yiyan). In the default `ai_mode=browser` mode no calibration or window switching is needed; the external AI window mode is still available.

#### Super Mode and Reconnect

Super mode navigates to the task list, picks cards by subject, reads questions via CDP, switches subjects/cards automatically and supports essay questions. When the device disconnects, the task pauses and reconnects automatically, resuming from the current question without re-tapping options.

#### Export and Stability Fixes

Grading results are exported to Markdown / Excel together with the correct answer; interstitial popup close detection now adapts to ring size across devices; essay questions retry via the retry button on server "服务出错，请重试" errors. Stop entries are limited to in-window Esc and the emergency stop button with source logging, and run logs are saved to `logs/run_*.log`.

</details>

----

以下是详细内容：

<details open>
<summary><b>v4.0.0 (2026-12-16)</b></summary>

### 新增 | New

* Qt 6 / QML 五页界面（设备 / AI 网页 / 答题 / 日志 / 设置）与右侧实时预览画布、识别叠加层
* 5 套配色（默认浅色 + 4 套深色）、框选标定、窗口几何/置顶状态记忆
* RapidOCR（ONNX Runtime）OCR 引擎与内置 `models/rapid/` 模型，OCR 引擎抽象与参数旋钮（`ocr_engine` / `ocr_engine_options`）
* 内置浏览器 AI 答题（Qt WebEngine，8 个 AI 站点适配、`ai_mode=browser` 默认免标定、运行期可隐藏浏览器）
* 外部 AI 窗口模式保留（`ai_mode=window`）
* 代码块题自动点「复制」取原文、CDP 题干清洗（去掉「复制」、语言标签与隐藏副本）
* 超能模式：自动进入任务列表、按科目挑卡、仪表盘与 CDP 读题、自动换科/换卡
* 简答题自动作答（含服务端报错点重试按钮，最多 3 次）
* 设备断线自愈：离线暂停、轮询重连、恢复后从当前题继续
* 判分结果导出 Markdown / Excel（xlsx），判分页正确答案读取
* `大扫除小助手.exe --self-check` 无界面环境自检（adb / OCR 模型 / 内置浏览器）

### 改进 | Improved

* 启动与预览：预览抓帧失败自动退避重试、设备后插自动出帧；scrcpy 启动跨进程去重
* 停止入口收敛为窗口内 Esc 与【紧急停止】按钮，日志写明停止来源
* 运行日志按次落盘 `logs/run_*.log`（不受界面 800 行上限裁剪），终端与日志页统一 UTF-8
* 打包改用 `tools/build.py`（PyInstaller onedir），裁剪 Qt 多语言翻译，目录结构自检
* 设备连接日志更正：关闭手机屏幕时右侧预览仍实时刷新
* 超能模式：大科目汇总只认科目维度、任务目标漏读时按完成率自洽反推、结果页点「返回」并确认离开练习页

### 修复 | Fix

* 插屏广告关闭键在部分机型（如 K80）漏检：半径改为按径向剖面峰值自适应，并处理入场/淡出动画吞点
* 简答题遇服务端「服务出错，请重试」时不重发：自动点错误提示后的重试按钮并等待页面接上，防止连点；遗留报错不重答同一题
* 多项题面解析修复：折行选项归属、选项行首残渣/重复拼接、竖带槽位归属、短选项被当水印丢弃等
* 判分页答案解析读取、提交/判分状态误判等稳定性修复

### 文档 | Docs

* README 重写为 V4.0（Qt/QML 界面、RapidOCR、内置浏览器、超能模式、打包版说明）
* 依赖清单更新：`requirements.txt` 增 rapidocr-onnxruntime / onnxruntime，`requirements-full.txt` 补齐与开发环境一致

### 其他 | Other

* 版本号 `APP_VERSION` → V4.0
* 新增 `.github/workflows/build-exe.yml` 支持 GitHub Actions 云端构建 Windows exe

</details>
```

> 待你审阅时可按实际语气删减条目（尤其「修复」里概括性的几条）。日期 `2026-12-16` 是草稿日期，发版当天可改成实际日期。

---

## §7. `tools/sync_release.py` 改动点（把 OCR 模型与参数模板纳入发布/镜像）

当前 `collect_targets()` 只收 `SOURCE_FILES`（逐个）与 `SOURCE_DIRS`（`core`、`ui`，按 `SYNC_EXTS` 过滤 `.py/.json/.md/.qml` 与无后缀 `qmldir`），且 `iter_dir_files` 对 `__pycache__` 之外所有目录递归。最小改法（二选一）：

**改法 A（推荐，均改 `SOURCE_FILES`，改动最小、语义最清楚）**

```python
SOURCE_FILES = (
    "main.py",
    ...
    "LICENSE",
    "params.example.json",
    "models/rapid/ch_PP-OCRv4_det_infer.onnx",
    "models/rapid/ch_PP-OCRv4_rec_infer.onnx",
    "models/rapid/ch_ppocr_mobile_v2.0_cls_infer.onnx",
)
...
RELEASE_ONLY = ("README.md", "CHANGELOG.md", ".gitignore")
```

- `SOURCE_FILES` 里的相对路径可以带子目录，`sync_files()` 用 `os.path.join(RELEASE, rel)` 与 `os.makedirs(parent)`，天然支持。
- `params.example.json` 本来在 release 源目录手写（`RELEASE_ONLY` 不会拷），别把它同时放进 `SOURCE_FILES` 和工作区根 —— 两处内容必须一致，否则会互相覆盖。**建议只放 `RELEASE_ONLY`**（release 源目录 → 镜像到 git），不用改 `SOURCE_FILES`；模型 3 个 onnx 放 `SOURCE_FILES`，由工作区 `models/rapid/` 同步到 release 源目录。

**改法 B（更短但会放宽整目录过滤）**：`SOURCE_DIRS` 加 `"models/rapid"`、`SYNC_EXTS` 加 `".onnx"`。缺点：以后 `models/` 下任何 `.onnx` 都会被同步，且 `SYNC_EXTS` 是所有目录共用的。

配套：
- 在 `release\大扫除小助手-source\` 放置 `params.example.json`，并把 `"params.example.json"` 加入 `RELEASE_ONLY`（避免 `report_extra()` 打出「未纳管文件」提示）。
- `core/ocr/paddle_engine.py` 已在工作区删除；`SOURCE_DIRS` 的 `core` 是整目录递归，不必改白名单，但 release 源目录的旧文件不会被自动删（`sync_files` 只增量不删除），要手动删掉 release 源目录与镜像仓里的 `core/ocr/paddle_engine.py`（镜像仓用 `git rm`）。
- 改完跑一次全量单元测试（现在没有针对 `sync_release.py` 白名单的测试；手动看 `sync_release.py` 输出即可）。

---

## §8. `.github/workflows/build-exe.yml` 草案（放镜像仓 `.github/workflows/`，不进 sync）

```yaml
name: Build Windows EXE

on:
  push:
    tags:
      - "v*.*.*"          # 只匹配三段正式版本标签（v4.0.0），不匹配 v4-s21-* 备份标签
  workflow_dispatch:       # 手动在 Actions 页面触发试跑

permissions:
  contents: write           # gh release upload 需要写 Release

jobs:
  build:
    runs-on: windows-latest

    steps:
      - name: Checkout
        uses: actions/checkout@v4

      - name: Set up Python 3.9
        uses: actions/setup-python@v5
        with:
          python-version: "3.9"
          cache: "pip"

      - name: Install dependencies
        run: |
          python -m pip install --upgrade pip
          pip install -r requirements-full.txt

      - name: Prepare params.json
        run: Copy-Item params.example.json params.json

      - name: Run unit tests
        run: python -m unittest discover -s tests

      - name: Build onedir
        run: python tools/build.py --windowed

      - name: Self-check built exe (no GUI)
        shell: pwsh
        run: |
          $exe = "_build\dist\大扫除小助手\大扫除小助手.exe"
          if (-not (Test-Path $exe)) { throw "找不到构建产物：$exe" }
          & $exe --self-check
          if ($LASTEXITCODE -ne 0) { throw "自检未通过，退出码 $LASTEXITCODE" }

      - name: Zip release folder
        shell: pwsh
        run: |
          $tag = if ($env:GITHUB_REF -like "refs/tags/*") { $env:GITHUB_REF -replace "^refs/tags/", "" } else { "manual" }
          # GitHub Release 资产名只保留 ASCII（非 ASCII 字符会被剥离），zip 内目录仍是「大扫除小助手」
          $zip = "spring-cleaning-helper-$tag-win64.zip"
          $sevenZip = "C:\Program Files\7-Zip\7z.exe"
          if (Test-Path $sevenZip) {
            7z a -tzip -mx=5 $zip "_build\dist\大扫除小助手"
          } else {
            Compress-Archive -Path "_build\dist\大扫除小助手" -DestinationPath $zip -CompressionLevel Optimal
          }
          "ZIP_NAME=$zip" | Out-File -FilePath $env:GITHUB_ENV -Encoding utf8 -Append

      - name: Upload artifact
        uses: actions/upload-artifact@v4
        with:
          name: exe-win64
          path: ${{ env.ZIP_NAME }}
          retention-days: 30

      - name: Attach zip to GitHub Release
        if: startsWith(github.ref, 'refs/tags/')
        shell: pwsh
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: |
          gh release upload ${{ github.ref_name }} "${{ env.ZIP_NAME }}" --clobber
```

使用说明：
1. 先把本文件提交到镜像仓（建议先提交到 `feature/v4`，合并进 `main` 后，再推 `v4.0.0` 标签，否则触发时远端没有这个 workflow）。
2. 建议先用 `workflow_dispatch` 手动跑一遍确认从零安装依赖到出 zip 全通，再打 tag。
3. `--windowed` 构建的 exe 无控制台，`--self-check` 的打印输出在 runner 上可能看不到，工作流只依据退出码；本地验证时请用不带 `--windowed` 的构建看两关冒烟。
4. Release 文本先由本地 `gh release create ... --notes-file release/notes/v4.0.0.md` 建好；tag 推送后 workflow 运行约十分钟再把 zip `gh release upload` 上去（`--clobber` 允许重复上传）。若想先上传资产再补文本，也可先不建 Release，但 `gh release upload` 需要 Release 已存在，所以推荐「先建 Release（notes）→ 等 Actions 挂附件」。
5. 如不想让 Actions 自动挂附件，删掉最后一个 step 即可，zip 仍会作为 artifact 留在 Actions 页可下载（30 天）。

---

## §9. 需你确认 / 可能要调的点

1. ~~paddle 去留~~：**已拍板方案 1（删 paddle）**，代码 / 测试 / `requirements.txt` 已落盘，全量 1220 tests OK；本文 §2、§4、§6 已按此口径更新。
2. ~~README 草稿里的措辞~~：已按方案 1 改为「已移除 PaddleOCR，旧配置自动回落 rapid」。
3. **Release Notes 语言/详略**：现按 `v3.4.0.md` 格式（中文 Highlights + 英文折叠 + 详细清单）。
4. ~~Actions 是否启用，以及是否要我把 `sync_release.py` 改动、`params.example.json`、`.github/workflows/build-exe.yml` 实际落盘~~：**已启用并落盘（2026-12-18）**。`sync_release.py` 已纳入 `models/rapid/*.onnx` 与 `params.example.json` 并同步；workflow 在镜像仓 `main` 分支，`workflow_dispatch` 试跑（run 50211273897）成功，推 tag `v4.0.0` 的正式构建（run 50211984712）成功，Release 资产 `spring-cleaning-helper-v4.0.0-win64.zip`（254,519,994 字节，sha256 `b7c82e66…7519e46`）。
