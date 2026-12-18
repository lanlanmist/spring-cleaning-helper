# V4.0 发版 + Git 远端准备清单（已执行，2026-12-18 发布 v4.0.0）

> 生成时间：2026-12-16　｜　执行完成：2026-12-18　｜　状态：**已执行并发布 v4.0.0**（执行记录见 §7；下文第 0 节为发版前的盘点快照，保留作留档）
> 配套草稿见 [RELEASE_V4_DRAFTS.md](RELEASE_V4_DRAFTS.md)（版本号、依赖清单、README / CHANGELOG / Release Notes / GitHub Actions workflow 的可直接套用文本）。

---

## 0. 三棵树的现状盘点

| 位置 | 角色 | 当前状态 |
|---|---|---|
| `d:\Code\Python\spring-cleaning-helper` | 开发工作区（**不是 git 仓库**） | 最新代码：1222 tests OK；含 S22 简答题、K80 插屏修复、简答题服务端报错重试 |
| `D:\Code\Git_Repo\spring-cleaning-helper` | 官方推送镜像仓 | 当前分支 `feature/v4` @ `ca74d6f`，工作区干净；无上游分支；`origin = https://github.com/lanlanmist/spring-cleaning-helper.git` |
| `release\大扫除小助手-source` | 用户拿到的源码目录 | 落后于工作区（见下表），README/CHANGELOG 仍是 V3.4 |
| `release\notes\` | GitHub Release 文本（不进 git） | 只有 `v3.4.0.md`，缺 `v4.0.0.md` |
| `_snapshots\` | 本地快照备份（不进 git） | 最新 `v4-s21-stop-source-and-runlog.zip`（2026-12-04）；S22 及之后的改动没有快照 |

### 0.1 分支与远端

- 本地分支：`main`（`a252748` `Release v3.4.0`，跟踪 `origin/main`）、`develop`（`f5c8635`，跟踪 `origin/develop`）、`feature/v4`（`ca74d6f`，**无上游**）、`archived/AutoOCR`（跟踪 `origin/AutoOCR`）。
- 祖先关系：`develop ⊆ main ⊆ feature/v4`（`main..develop` 0 个提交、`develop..main` 10 个提交）。
- 远端分支只有 `main`、`develop`、`AutoOCR`；**`feature/v4` 和全部 `v4-s*` 标签都还没推**。
- 镜像仓没有 `.github/`。

### 0.2 文件差异

| 对比 | 只在工作区 | 只在对方 | 内容不同 |
|---|---:|---:|---:|
| 工作区 ↔ 镜像仓（core/ui/tests/tools + 根文件） | 4（`core/essay.py`、`core/popup.py`、`tests/test_essay.py`、`tests/test_popup.py`） | 0 | 26 |
| 工作区 ↔ `release\大扫除小助手-source` | 101（全部 `tests/*`、`tools/*`、`core/appname.py`、`core/essay.py`、`core/popup.py`、`core/subjects.py` 等） | 0 | 33（含 `config.py`、`requirements*.txt`、`ui/` 与多页 QML 等） |

### 0.3 已识别的发版阻塞项

| # | 阻塞项 | 现状 | 处理方式 |
|---|---|---|---|
| 1 | 版本号 | `config.py` 仍是 `APP_VERSION = "大扫除小助手 V3.4"` | 改 `V4.0`（`sync_release` 会校验 README 首行与 CHANGELOG `## V4.0`） |
| 2 | README | `release` 源目录里的 README 仍是 V3.4（PaddleOCR / Tk / 外部 AI 窗口 / 标定流程），已与 V4 不符 | 按草稿重写（首行含 `V4.0`） |
| 3 | CHANGELOG / notes | 缺 `## V4.0` 条目、缺 `release/notes/v4.0.0.md` | 按草稿补；notes 不进 git，只用于 `gh release create --notes-file` |
| 4 | `requirements-full.txt` | 相对 `.venv`（pip freeze）缺 3 项：`PyYAML==6.0.3`、`onnxruntime==1.19.2`、`rapidocr-onnxruntime==1.4.4`；且仍含 paddle 链 | 在干净 Python 3.9 venv 装好新 `requirements.txt` 后 `pip freeze` 重生成（开发 `.venv` 仍装着 paddle，直接 freeze 会带回来） |
| 5 | `requirements.txt` | **已更新**（2026-12-18）：去掉 `paddleocr`/`paddlepaddle`，补上 `rapidocr-onnxruntime==1.4.4`、`onnxruntime==1.19.2`；`mss`/`pyautogui`/`pyperclip` 仍被 `core/aibridge.py`、`core/codeblock.py` 使用，保留 | 已落盘 |
| 6 | OCR 模型未入仓 | `models/rapid/` 三个 onnx（共 **16.2 MB**）既不在 release 源目录也不在 git；`build.py` 前置检查要求 ≥3 个 onnx | 建议改 `tools/sync_release.py` 白名单纳入 `models/rapid` 并提交进 git（草稿里有改法） |
| 7 | `params.json` 被忽略但构建必需 | `params.json` 在 `.gitignore` 里、不在 release 源目录；`build.py` 的 `SIDECARS` 要求存在，**GitHub Actions 干净克隆会直接 precheck 失败** | 新增 `params.example.json` 入仓；CI 构建前复制成 `params.json`（build.py 不改也能过） |
| 8 | 台账 / 快照缺口 | S22（简答题及后续修复）未写进 `docs/V4_PLAN.md` 台账，`V4_PLAN` 结尾仍写「之后：S9 打包发版」；最新快照是 v4-s21 | 按备份纪律补一段 §9.2 台账 + `tools/snapshot.py v4-s22-...` |
| 9 | 远端分支/标签 | `feature/v4` 无上游、`v4-s*` 标签仅本地 | 推送 `feature/v4`（`v4-s*` 备份标签可选，见第 3 节注意） |

### 已拍板 / 剩余决定

- **A. `paddle` provider：已定「删」（2026-12-18 已落盘代码改动）**。工作区已删 `core/ocr/paddle_engine.py`，`core/ocr/__init__.py` 只留 rapid（旧配置 `ocr_engine=paddle` 自动回落 rapid）；`tests/test_ocr_provider.py` 已改（全量 **1220 tests OK**）；`requirements.txt` 已去掉 `paddleocr`/`paddlepaddle` 并补上 rapid/onnxruntime；`config.py` 的 Paddle 环境变量与 `MODEL_DIR(paddle_models)` 已清；`ocr_engine.py` / `core/ocr/base.py` / `core/ocr/rapid_engine.py` / `tools/check_gold.py` 的 paddle 字样与选项已清。
  - 仍未做：`requirements-full.txt` 要在干净 venv 重生成（当前 `.venv` 还装着 paddle，直接 freeze 会带回来）；`release\大扫除小助手-source\core\ocr\paddle_engine.py` 与镜像仓里的同名文件要在同步时手工删除（`sync_release` 只增量不删）。
  - 历史开发工具 `tools/bench_ocr.py` / `tools/spike_ocr.py` / `tools/build_smoke.py` 里还留有 S3 时代的 paddle 对比字样（不在打包链路；需要的话后续顺手清）。
- **B. 要不要在造发的 `v4` 镜像仓里启用 GitHub Actions 云构建 exe**（见第 4 节）
  - 推荐：**要**，省得本地打包 + 上传 250~300MB 压缩包。前提是先解决上面第 6、7 项（models 入仓、params.example.json）。

---

## 1. 发版要改的文件（执行时按这个清单动）

> README.md / CHANGELOG.md 是 `RELEASE_ONLY`，只存在于 `release\大扫除小助手-source\`（和镜像仓根目录），工作区根目录没有；改这两份请改 **release 源目录**，之后由 `sync_release --git-mirror` 镜像过去。

| 文件（相对工作区或 release 源目录） | 动作 | 草稿位置 |
|---|---|---|
| `config.py` | 改 `APP_VERSION = "大扫除小助手 V4.0"`（第 24 行） | 草稿 §1 |
| `requirements.txt` | **已改**（去掉 paddle，补 rapid/onnxruntime） | 草稿 §2 |
| `requirements-full.txt` | **待做**：在干净 Python 3.9 venv 按新 `requirements.txt` 安装后 `pip freeze` 重生成 | 草稿 §2 |
| `tools/sync_release.py` | 把 `models/rapid` 的 3 个 onnx 纳入同步（`SYNC_EXTS` 加 `.onnx`、`SOURCE_DIRS` 加 `models/rapid`，或加进 `SOURCE_FILES`）；`RELEASE_ONLY` 加 `"params.example.json"` | 草稿 §7 |
| `release/大扫除小助手-source/params.example.json` | 新建：默认参数模板（可由当前 `params.json` 去掉 `ui_window` 后另存；内容本身已是默认包名/步骤，无隐私） | 草稿 §3 |
| `release/大扫除小助手-source/README.md` | 重写为 V4.0（首行含 `V4.0`） | 草稿 §4 |
| `release/大扫除小助手-source/CHANGELOG.md` | 顶部插 `## V4.0` 节 | 草稿 §5 |
| `release/notes/v4.0.0.md` | 新建（格式照 `v3.4.0.md`） | 草稿 §6 |
| `docs/V4_PLAN.md` | §9.2 末尾补 S22（简答题 / 后续修复）台账；§9.3 把已处理的挂账勾掉 | 执行时补 |
| `D:\Code\Git_Repo\spring-cleaning-helper\.github\workflows\build-exe.yml` | 新建（只在镜像仓，不进 sync 白名单；`sync_release` 不会动它） | 草稿 §8 |

`params.json` 本身不用手改（被 gitignore；`ui/params_model.py` 运行时会自动写 `app_version`）。

---

## 2. 发版前验证清单（执行时逐条打勾）

- [x] `.venv\Scripts\python.exe -m unittest discover -s tests` → **1220 tests OK**（2026-12-18 干净 venv 实测；清理 tools 后复测 22.3s，**不需要连手机**）
- [x] `tools\check_gold.py rapid` → 8/8、题干相似度 1.000
- [x] `tools\audit_screens.py --last 3 --report _build/audit_v4.txt` → 93 张：EMPTY 36 · JUNK 0 · DOT 0 · DUP 0 · GAP 0 · NOCORRECT 1 · STATE 0（37 处待查均为历史截图回放：`20261209_090903/截图/003_091106.png` NOCORRECT 1 处；`20261210_101935` 13 处与 `20261216_144809` 23 处 EMPTY，属无选项页/简答等页面，审计只认选择/判分两态）；不影响本次发版，见 §7
- [x] `tools\sync_release.py` → 自检通过（README 标题含 V4.0、CHANGELOG 含 V4.0、compile 通过、adb 齐全、0 问题；同步 45 文件）
- [x] `tools\sync_release.py --git-mirror D:\Code\Git_Repo\spring-cleaning-helper` → 镜像 57 个变化文件（另加 models 3 个、params.example.json 1 个）
- [x] 镜像仓 `git status`：无意外删除、无 `logs/`、`__pycache__`、`params.json` 被跟踪（`core/ocr/paddle_engine.py` 已 `git rm`）
- [x] 镜像仓 `git ls-files models params.example.json` 能看到 3 个 onnx + 模板（提交 `5d26791`）
- [ ] 镜像仓临时解压/直接运行冒烟：未单独做；云端构建的 `大扫除小助手.exe --self-check` 通过，GUI 冒烟待解压 Release zip 后本机确认
- [x] 快照：`.venv\Scripts\python.exe tools\snapshot.py v4-s22-essay-and-popup` 成功（186 文件，3602.8KB，sha256 `bbb9250b…a980f9`）

---

## 3. 执行步骤（按序；**现在都不要跑**）

> 所有命令都在 PowerShell；`git -C` 指向镜像仓，避免 `cd` 丢失工作目录。中文提交信息先写 UTF-8 文件再 `git commit -F`，避免 GBK 乱码。

### 第 0 步：代码与文档准备（对应第 1 节表格）
paddle 移除与 `requirements.txt` 已于 2026-12-18 落盘；剩余：在干净 venv 重生成 `requirements-full.txt`、改 `config.py` 版本号、改 `tools/sync_release.py`、在 release 源目录写 `params.example.json` / `README.md` / `CHANGELOG.md`、写 `release\notes\v4.0.0.md`、补 `docs\V4_PLAN.md`。然后跑第 2 节前 3 条验证。

### 第 1 步：补快照（备份纪律）
```powershell
Set-Location d:\Code\Python\spring-cleaning-helper
.venv\Scripts\python.exe tools\snapshot.py v4-s22-essay-and-popup
```
> 若 S22 之后拆了多拍，可按 `v4-s22-*` 分别命名；`snapshot.py` 拒绝覆盖同名。

### 第 2 步：同步发布目录 + 镜像到 git 工作区
```powershell
Set-Location d:\Code\Python\spring-cleaning-helper
.venv\Scripts\python.exe tools\sync_release.py
.venv\Scripts\python.exe tools\sync_release.py --git-mirror D:\Code\Git_Repo\spring-cleaning-helper
```
说明：
- `sync_release.py` 不带 `--check` 才会写入发布目录并做语法编译校验；带 `--git-mirror` 才镜像 `docs/tests/tools` 与发布目录到镜像仓。
- 它**只增量覆盖、从不删除**。工作区已删的 `core/ocr/paddle_engine.py` 不会自动从发布目录/镜像仓消失，同步前要手工删掉 `release\大扫除小助手-source\core\ocr\paddle_engine.py`，并在镜像仓 `git rm core/ocr/paddle_engine.py`；同时检查 `git status` 是否有其它应删的残留。
- `release\大扫除小助手-source\logs\`、`__pycache__` 不会被 git 跟踪（`.gitignore` 已忽略），但 `git status` 里可能看到未跟踪项，提交时不要 `git add -f` 它们。

### 第 3 步：镜像仓提交（feature/v4）并推送
```powershell
Set-Location D:\Code\Git_Repo\spring-cleaning-helper
git status
git add -A
# 提交信息写到 UTF-8 文件后：
git commit -F D:\Code\Python\spring-cleaning-helper\_build\release_commit.txt
git push -u origin feature/v4
```
提交信息建议（Conventional Commits + 中文描述 + `*` 列表）：
```
feat: V4.0 发版准备——Qt/QML 新界面、RapidOCR、内置浏览器答题、超能模式与断线自愈

* 版本号升到 V4.0，更新 README / CHANGELOG / requirements 清单
* 纳入 models/rapid 与 params.example.json，补齐打包与 CI 所需资源
* 同步 S22 简答题、K80 插屏修复、服务端报错重试等最新改动
```
> 若同时想推本地备份标签（`v4-s*`）：建议**逐个推**需要的标签，而不是 `git push origin --tags`——否则 tag 推送会触发下面 GitHub Actions 的 `v*` 过滤（草稿里的 workflow 已限定 `v*.*.*`，不含 `v4-s*`，但逐个推最稳）。

### 第 4 步：合并 develop → main（Release v4.0.0）并打标签
```powershell
Set-Location D:\Code\Git_Repo\spring-cleaning-helper
git fetch origin
git checkout develop
git merge --no-ff feature/v4 -m "Merge branch 'feature/v4' into develop"
git checkout main
git merge --no-ff develop -m "Release v4.0.0"
git tag -a v4.0.0 -m "Release v4.0.0"
git push origin develop main v4.0.0
```
说明：当前 `develop ⊆ main ⊆ feature/v4`，这两次合并都不会有冲突（无分叉）；`origin/develop`、`origin/main` 没有本地未推的提交，`fetch` 只是确认远端没新提交。若远端保护规则或别人推过提交，先看 `git status` 再决定，不要强推。

### 第 5 步：建 GitHub Release（只上传文本 notes；exe 见第 4 节）
```powershell
$env:HTTP_PROXY="http://127.0.0.1:1081"
$env:HTTPS_PROXY="http://127.0.0.1:1081"
$env:GH_PROXY="http://127.0.0.1:1081"
gh release create v4.0.0 --repo lanlanmist/spring-cleaning-helper `
  --title "v4.0.0" `
  --notes-file d:\Code\Python\spring-cleaning-helper\release\notes\v4.0.0.md `
  --latest
# 验证：
gh release view v4.0.0 --repo lanlanmist/spring-cleaning-helper
```
> **gh 必须显式设代理**（`127.0.0.1:1081`），否则 2.105.0 容易直连超时。`release/notes/` 不进 git，所以 notes 文本由本地 `--notes-file` 带入，这是最省事的方式。

### 第 6 步（可选）：推送备份标签
```powershell
Set-Location D:\Code\Git_Repo\spring-cleaning-helper
git push origin v4-s21-stop-source-and-runlog v4-s21-docs   # 示例；按需逐个推
```

---

## 4. GitHub Actions 云端编译 exe（可行性 + 落地方式）

### 结论
**可以，而且推荐。** 你不用自己上传 584MB 目录或 ~250-300MB 压缩包：GitHub Actions 在云端 `windows-latest` 上克隆仓库 → 装依赖 → `python tools/build.py --windowed` → 压缩 → 自动 `gh release upload` 挂到 v4.0.0 Release 资产。仓库是 public，标准 runner 免费。

### 方案对比

| 方式 | 要你上传的东西 | 构建耗时 | 备注 |
|---|---|---|---|
| **A. GitHub Actions 云构建（推荐）** | 只需推源码 + 约 41MB 的 `adb/`、`models/rapid/`（adb 已在 git） | pip 安装 + 打包约 10~20 分钟（去 paddle 后更快） | 质量取决于 runner 与本地是否一致；无头 runner 不做 GUI 冒烟，改用 `--self-check` 退出码验证 |
| B. 本地 `tools/build.py --windowed` 后 `gh release upload` | 本地上传 ~250-300MB zip | 本地约 2~3 分钟（V4_PLAN 实测 105~195s） | 上行带宽慢的话上传久；优势是本地能看到 GUI 冒烟与真机验证 |

两者可以并存：**先本地打一次确保能过（可选），日常发版走 Actions**。

### 云构建的前提条件（必须先做）

1. **依赖清单修好**：`requirements-full.txt` 补 `rapidocr-onnxruntime==1.4.4`、`onnxruntime==1.19.2`、`PyYAML==6.0.3`；`tools/build.py` 还依赖 `pyinstaller==6.18.0`（full 里已有）。
2. **模型入仓**：`models/rapid/` 三个 onnx（16.2MB）提交进 git（单文件 4.7/10.8/0.6MB，远低于 GitHub 100MB 限制）；同时改 `tools/sync_release.py` 使其同步（草稿 §7）。
3. **`params.json` 模板入仓**：仓库里放 `params.example.json`（被 gitignore 排除的是 `params.json` 不是它）；workflow 构建前 `Copy-Item params.example.json params.json`。否则 `tools/build.py` 的 `precheck()` 会报「旁挂资源缺失：params.json」。
4. `adb/`（25MB）已在 git，无需额外处理；`README.md` / `CHANGELOG.md` 已在 git 根目录，`build.py` 找旁挂资源会回退到根目录，能找到。
5. **无头 runner 的冒烟策略**：`tools/build.py --windowed` 会跳过冒烟（脚本第 386 行起，`--windowed` 没有 stdout 看不到 `[qt] QML 载入`）。所以 CI 里用 `--windowed` 构建后，单独跑一次 `大扫除小助手.exe --self-check` 并判退出码（它无界面检查 adb / RapidOCR 模型 / Qt WebEngine，退出码 0 即通过）。注意 windowed 版 exe 无控制台，`--self-check` 的打印文字可能看不到，**只以退出码为闸门**；GUI 真窗口冒烟留给本机（本地 `tools/build.py` 不加 `--windowed` 会跑两关）。
6. **notes 文件不用入仓**：GitHub Release 文本继续由本地 `gh release create --notes-file release/notes/v4.0.0.md` 创建（第 5 步），workflow 只负责把 exe zip `gh release upload` 上传到已存在的 Release；顺序上 tag 推送触发构建（~10+ 分钟），本地紧接着 `gh release create` 即可，workflow 上传用 `--clobber`，早到晚到都不会冲突。
7. **workflow 放哪**：镜像仓目前没有 `.github/`。直接在 `D:\Code\Git_Repo\spring-cleaning-helper\.github\workflows\build-exe.yml` 新建并提交（`sync_release` 不管理 `.github`，不会被覆盖）；草稿在 `RELEASE_V4_DRAFTS.md` §8。

### 云构建流程（workflow 草案核心步骤）

1. `actions/checkout@v4`
2. `actions/setup-python@v5`：`python-version: "3.9"`（与开发环境 3.9.13 对齐），按需 `cache: pip`
3. `pip install -r requirements-full.txt`（窗口组装 PySide6、PyInstaller、rapidocr、onnxruntime、openpyxl 等）
4. `python -m unittest discover -s tests`（可选但建议：先测再打包）
5. `Copy-Item params.example.json params.json`
6. `python tools/build.py --windowed`（产物 `_build\dist\大扫除小助手\`，约 584MB）
7. `& "_build\dist\大扫除小助手\大扫除小助手.exe" --self-check`，退出码非 0 即构建失败
8. 压缩：`7z a -tzip -mx=5 大扫除小助手-v4.0.0-win64.zip _build\dist\大扫除小助手`（runner 自带 7-Zip；或 `Compress-Archive` 但更慢、体积略大）
9. `actions/upload-artifact@v4`（可选，留 90 天备份）
10. `gh release upload v4.0.0 大扫除小助手-v4.0.0-win64.zip --clobber`（`GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}`；workflow 需 `permissions: contents: write`）

### 触发方式
- `on: push: tags: ["v*.*.*"]`（只匹配三段 semver 正式标签如 `v4.0.0`，不匹配 `v4-s21-*` 备份标签）
- `on: workflow_dispatch:`（手动在 Actions 页点一次，试跑用）

### 需要知道的限制/注意
- GitHub Release 单资产上限 2GB；我们的 zip 约 250-300MB，远低于上限；artifact 免费额度够用（public 仓不限）。
- Git 仓库总大小建议 <1GB；本仓推完约 40-50MB（`adb/` 25MB + onnx 16MB + 源码/夹具几 MB），完全没问题。
- 首次跑 Actions 前，需要在推送 tag **之前**就把 `.github/workflows/build-exe.yml` 提交到 `main`（或先 `workflow_dispatch` 试跑成功，再打 tag 发版），否则推 `v4.0.0` 时远端还没有 workflow。
- 云端产物没有跑过真机 GUI 冒烟，**建议正式挂给用户前你在自己电脑上解压 zip 双击跑一次**（或者本地先 `tools\build.py --windowed` + 自检对照）。
- 若以后改 `params.example.json` 或增删 `SIDECARS`，记得 workflow 第 5 步的复制文件名保持一致。

---

## 5. 执行完的验收清单

- [x] 测试全绿（**1220 OK**）；`check_gold` rapid 8/8；`audit_screens` 见下行说明
- [x] `sync_release.py` 自检通过（0 问题）；镜像仓改动已提交且工作区干净
- [x] 远端 `origin` 上能看到 `feature/v4`（`5d26791`）、`develop`（`62c8f7b`）、`main`（`e34c29c`）最新提交与 `v4.0.0` 标签
- [x] GitHub Release `v4.0.0` 已发布（Latest），notes 取自 `release/notes/v4.0.0.md`
- [x] Release 资产 `spring-cleaning-helper-v4.0.0-win64.zip`（254,519,994 字节，sha256 `b7c82e66…7519e46`）；云端 `--self-check` 通过；本机解压后双击开窗口待你确认
- [ ] `audit_screens` 七项全 0：本次 93 张中 EMPTY 36 / NOCORRECT 1（历史截图批次，未阻塞发版，明细见 §7）
- [x] 本地 `_snapshots/` 有 v4-s22 新快照；`docs/V4_PLAN.md` 台账已补

## 6. 回滚 / 纠错

- **未推送前**：直接改源文件重跑 `sync_release.py --git-mirror ...`；镜像仓未提交的改动可 `git restore` 局部撤回（不要 `git clean -fd` 乱删未跟踪文件）。
- **已推 `feature/v4`、未动 main**：在 `feature/v4` 上追加修复提交即可，不影响远端 main 的 V3.4。
- **已发 v4.0.0 Release 才发现问题**：不要移动/删除已发布的 `v4.0.0` 标签（遵守备份纪律「只增不删」）；修好后按同样流程发 `v4.0.1`，用 `gh release edit` 改 notes 或 `--latest` 切到新版本。
- **任何代码回退**：解压 `_snapshots/v4-s21-stop-source-and-runlog.zip`（或新打的 v4-s22）到空目录即可得到该拍完整可跑源码。

---

## 7. 执行记录（2026-12-18）

### 环境与依赖
- 旧 `.venv` 改名留档 `.venv-v3.4-backup`，旧清单改名留档 `requirements-full.v3.4.bak.txt`（等用户日后指令再删）。
- 新建干净 `.venv`：Python 3.9.13（`C:\Users\milks\AppData\Local\Programs\Python\Python39\python.exe`），装 `requirements.txt` + `pyinstaller==6.18.0`。
- `requirements-full.txt` 在干净环境 `pip freeze` 重生成：40 项，无任何 paddle 包。
- 测试：**1220 tests OK**（首次 16.7s，清理 tools 后复测 22.3s）；金标 rapid 8/8、题干相似度 1.000。
- `tools/audit_screens.py --last 3 --report _build/audit_v4.txt`：93 张，EMPTY 36 / NOCORRECT 1 / 其余五项 0。
  - NOCORRECT：`screenshots/20261209_090903/截图/003_091106.png`（判分页未取到「正确答案：X」）。
  - EMPTY：`screenshots/20261210_101935/截图` 13 张、`screenshots/20261216_144809/截图` 23 张（审计只认选择/判分两态，无选项页/简答等页面会报 EMPTY）。
  - 以上均为历史截图回放结果，不涉及本次发版改动，未阻塞发版。

### 发版文件与同步
- `config.py`：`APP_VERSION = "大扫除小助手 V4.0"`。
- `tools/sync_release.py`：`SOURCE_FILES` 纳入 `models/rapid/*.onnx`（3 个），`RELEASE_ONLY` 加 `params.example.json`，`report_extra()` 按顶层名放行子目录。
- `tools/snapshot.py`：排除一切 `.venv*` 目录（避免收进 `.venv-v3.4-backup`）。
- 清理 `tools/`、`tests/` 中 S3 时期 paddle 字样（`bench_ocr.py` 只跑 rapid，`spike_ocr.py` 默认 rapid，`build_smoke.py` / `ocr_smoke.py` / `build.py` 注释清理，`test_bench_ocr.py` 改默认断言）。
- 新建/重写：`release/大扫除小助手-source/params.example.json`、`README.md`（V4.0）、`CHANGELOG.md`（顶部 `## V4.0`）、`release/notes/v4.0.0.md`、`docs/V4_PLAN.md` S22 台账、快照 `_snapshots/v4-s22-essay-and-popup.zip`。
- 删除 `release/大扫除小助手-source/core/ocr/paddle_engine.py` 与镜像仓 `core/ocr/paddle_engine.py`（`git rm`）。
- `sync_release.py` 同步 45 文件、自检 0 问题；`--git-mirror` 镜像 57 个变化文件。

### Git 与 GitHub Actions
- 镜像仓 `feature/v4` 提交 `5d26791` 并推送。
- `feature/v4` → `develop`（`a154395`）→ `main`（`08e80f1 Release v4.0.0`），推送。
- 试跑：`gh workflow run build-exe.yml --ref main` → run [50211273897](https://github.com/lanlanmist/spring-cleaning-helper/actions/runs/50211273897) 成功（4m28s），步骤：依赖安装 / 1220 单测 / `build.py --windowed` / exe `--self-check` / 压缩 / artifact `exe-win64`（252,876,051 字节）。
- 打 annotated tag `v4.0.0` 并推送 → 正式 run [50211984712](https://github.com/lanlanmist/spring-cleaning-helper/actions/runs/50211984712) 成功（3m32s），自动挂 Release 资产。
- Release：[v4.0.0](https://github.com/lanlanmist/spring-cleaning-helper/releases/tag/v4.0.0)（Latest），notes 用 `release/notes/v4.0.0.md`。
- 踩坑：GitHub Release 资产名会剥离非 ASCII 字符，首次上传的「大扫除小助手-v4.0.0-win64.zip」变成 `-v4.0.0-win64.zip`。已用 PATCH 资产名改为 `spring-cleaning-helper-v4.0.0-win64.zip`（254,519,994 字节，sha256 `b7c82e66c85ac600ee3109fa52284e8d0e862c74b4a564129e66992727519e46`）；workflow 资产名同步改为 ASCII（develop `62c8f7b` → main `e34c29c`）。
- 注意：workflow 在 `v4.0.0` tag 上仍是旧的中文资产名版本（修复提交在其后），下一次 tag（如 v4.0.1）起生效；`v4.0.0` 的 zip 内目录名不受影响。
- 待你确认：下载 Release zip 解压后双击 `大扫除小助手.exe` 能正常开窗口（云端已过 `--self-check`，但无头 runner 不做 GUI 冒烟）。
