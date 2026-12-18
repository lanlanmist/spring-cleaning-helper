# V4.0 实现规划与备份台账

> 状态：**进行中**（S0 已完成）
> 起草：2026-11-20 ｜ 基线：`大扫除小助手 V3.4`
> 本文档是跨会话的唯一事实来源：接手时先读第 1、2、3 节与第 8 节台账，再动手。

---

## 1. 已定选型（不再讨论）

| 项 | 决定 | 理由 |
|---|---|---|
| Qt 绑定 | **PySide6** | Qt 官方绑定、LGPL 可闭源分发；PyInstaller 对 QtWebEngine 的 hook 最全 |
| OCR 引擎 | **RapidOCR + onnxruntime** | Paddle 模型的 ONNX 推理壳，输出可归一化到与 paddle 完全一致，`quiz_parser` 不用改 |
| 打包形态 | **onedir 主发布 + onefile 可选** | QtWebEngine 在 onefile 下要把 `WebEngineProcess.exe` 解到 temp 再拉起，偶发白屏；目录版启动 1–2 秒。注意：V3 放弃打包是 **paddle 时代**的结论，换 RapidOCR 后 onefile 在 S3 3.4 重新验证 |
| UI 迁移 | **直接替换 Tk，不做双 UI 并行** | 过渡期靠源码快照兜底，不留 `--ui` 开关 |
| 运行环境 | 沿用 `Python 3.9.13` 现有 `.venv` | PySide6 6.8 与 onnxruntime 均支持 3.9 |

### 由选型推出的三条硬约束

1. **直接替换 Tk** → 过渡期只有一条可用链路。S0 的 `v4-s0-baseline.zip` 必须能独立解压即跑。
2. **Qt WebEngine** → 内置浏览器只能长在 Qt 里，S6 不得早于 S5。同时 `gui_selectors.py`（外部 AI 框选标定）在 S5 会被删，但 S6 之前仍要用 pyautogui 老方案 → **S5 需先补一个约 80 行的 QML 版框选器**，待 S6 完成随 `legacy_ai` 一起删。
3. **onedir 主发布** → 整个应用打包归到 S9；但**OCR 的 onefile 冒烟必须在 S3 就验**（这是功能点 2 的唯一硬验收）。

附加收益：`pyautogui` / `pyperclip` / `keyboard`（全局 Esc 需管理员）在 V4 全部消失。

---

## 2. 目标目录结构

```
main.py                     # 唯一入口（Qt 引导）
config.py                   # 常量/路径/新参数键
core/                       # 零 UI 依赖，可 headless 测试
├── adb.py                  ← adb_service.py
├── layout.py               ← layout_profile.py
├── image.py                ← image_clean.py
├── parser.py               ← quiz_parser.py
├── codeblock.py            # 代码块「复制」按钮取原文 + 题面拼接（S6b-4）
├── config_store.py         # params.json 原子写 + RunConfig 快照（从 ocr_app 抽出）
├── capture.py              # 截图→抹水印→OCR→Frame(含 debug_items)
├── overlay.py              # 纯函数：把"程序眼里的页面"画出来
├── session.py              # 状态机（原 automation.py 去 Mixin 化，依赖注入 Adb）
├── exporter.py             # 判分导出：截图/ + md + xlsx
├── ocr/{base,paddle_engine,rapid_engine}.py  # 引擎 provider，输出扁平 [(box,(text,score))]
├── answer/
│   ├── extract.py          # 纯函数：从 AI 回复里提取选项字母
│   ├── browser_ai.py       # Qt WebEngine 驱动
│   └── legacy_ai.py        # pyautogui（S6 后删除）
├── cdp.py                  ← tools/cdp_probe.py 的 Session 生产化
└── supermode/{navigator,dashboard}.py
ui/
├── bridge.py models.py preview.py theme.py
└── qml/{Main,Theme}.qml + components/ + pages/
tools/
├── replay.py               # 离线回放（无设备跑整条视觉链路）
├── bench_ocr.py            # Paddle vs RapidOCR A/B
├── snapshot.py             # 一键源码快照（S0 已建）
├── sync_release.py         # 发布目录同步（S1 需扩展支持包目录）
└── build.py                # onedir / onefile
tests/                      # stdlib unittest，不引入新 dev 依赖
docs/V4_PLAN.md             # 本文档
```

---

## 3. 阶段总览

| 阶段 | 内容 | 依赖 | 可并行 | 规模 | 风险 |
|---|---|---|---|---|---|
| **S0** | 基线冻结 + 快照机制 + 本文档 | — | — | ~140 行 | 无 |
| **S1** | 离线测试基建（replay + tests + overlay 纯函数） | S0 | — | ~300 行 | 低 |
| **S2** | 判分导出（功能 4） | S1 | ✅ 与 S3 并行 | ~200 行 | 低 |
| **S3** | OCR 换 RapidOCR（功能 2） | S1 | ✅ 与 S2 并行 | ~320 行 | 中 |
| **S4** | core 分层 + Session 门面 | S2, S3 | — | ~1200 行（搬迁） | 中高 |
| **S5** | Qt/QML 外壳替换 Tk（功能 1 + 6a 显示端） | S4 | 5.2/5.3 可并行 | ~1900 行 | **高** |
| **S6** | 内置浏览器（功能 3） | S5 | ✅ 与 S7 并行 | ~850 行 | **高** |
| **S7** | 超能模式（功能 5） | S5 | ✅ 与 S6 并行 | ~750 行 | 高 |
| **S8** | 断线自愈（功能 6b） | S7 | — | ~150 行 | 中 |
| **S9** | 打包发版 V4.0 | S8 | — | ~200 行 | 中 |

净增约 2000 行（Tk 侧 1100 行被删），源码 3400 → 约 5300 行。

---

## 4. 阶段明细

### S0 基线冻结（已完成）

- `tools/snapshot.py`：生成 `_snapshots/<标签>.zip`，**同名已存在直接报错，绝不覆盖历史备份**；包内附 `SNAPSHOT_INFO.txt`（标签/时间/版本/逐文件 sha256）
- `_snapshots/v4-s0-baseline.zip`：S0 之前的 V3.4 全部源码（25 个文件）
- `D:\Code\Git_Repo` 建 `feature/v4` 分支 + `v4-s0-baseline` 标签
- 验收：解压 25 个源码文件齐全，`import ocr_app` 等 10 个模块全通过、版本为 `大扫除小助手 V3.4`

### S1 离线测试基建

- `core/overlay.py`：`render_overlay(pil_img, debug_items) -> pil_img`
  - `debug_items = {ocr_boxes, option_band, slots, click_point, state_label}`
  - **只负责画，不知道 UI 是什么** → S5 换 QPainter 时复用同一份数据，不做 Tk 版叠加层（避免白做）
- `tools/replay.py --shot x.png [--overlay out.png] [--json]`：无设备离线跑 `抹水印 → OCR → 解析 → 判态`，一次输出全部中间结果
- `tests/` 用 stdlib `unittest`；从 `screenshots/` 挑 6 张代表图（单选/多选/判断/判分页/超长题干/水印密集）作固定夹具
- `tools/sync_release.py` 扩展支持包目录（`core/`、`ui/`、`tests/` 必须能进发布目录）
- 验收：`python -m unittest discover -s tests -v` 全绿；replay 6 张图结论与人工一致

**完成态（2026-11-24）**

- 夹具实为 **9 个**（比计划多 3 个）：`q_single` / `q_multi` / `q_watermark` / `q_longpage`（答题页 4）、`s_submitted`、`r_correct` / `r_multi`、`g_end`、`n_desktop`，**5 种状态全覆盖**；只存 `ocr_lines`，31 KB，不进图片
- 断言 **28 条**（计划 ≥12）：判态回归 + **新旧实现等价性**（`VisionMixin._detect_state` vs `core.state.detect_state` 逐字段相等）+ 解析 + 叠加层几何 + 夹具自检
- replay 端到端（读图 → 抹水印 → OCR → 判态 → 解析）**9/9 与夹具期望一致，合计 14.4 s**（首张 4.3 s 含预热，后续 0.6–1.8 s/张）
- 叠加层证据留档：`_snapshots/v4-s1-overlays/`（9 张 png + `report.txt` 明细），不进 git
- `sync_release.py` 两层拆分落地：`SOURCE_DIRS=("core",)` 进发布目录；`--git-mirror` 额外镜像 `docs/tests/tools`
- **本阶段记录到的既有缺陷（S1 不修，交后续阶段）**：
  - 判分页的正确答案字母若是**独立彩色徽标**，OCR 不识别 → `extract_correct_answer` 返回 None（例：`screenshots/20261112_100511/003_100643.png`），S6 调试叠加层配套加兜底
  - **超长题干**把选项顶出屏幕时只能读到露出的选项（`q_longpage` 仅 A），需滚动找选项，归 S6/S7
- **竖带宽度自适应（S1 补丁，已入档）**：`option_band_tries=(0.20, 0.26, 0.14)`，首个“从 A 起连续且≥2”的档位即采用
  - 基准档 0.20 完整就返回 → **正常页面零额外 OCR**
  - 失败时先**加宽** 0.26：实测 `q_single` 字母右边界 `x1/W=0.213` 已越过 0.20，基准档会切掉字母
  - 再加宽无效则**收窄** 0.14：实测 `q_watermark` 基准档认成 A,B,D（正文并入竖带弄丢 C），0.14 档拿到完整 A,B,C,D
  - 三档都不完整时取槽位最多的一档作保底；代价：仅“全屏字母不全”的页面最多 3 次竖带 OCR（`q_longpage` 实测 542→1912 ms）
  - 实现 `core/band.py`（纯逻辑，OCR 回调注入）+ `tests/test_band.py`（11 条断言，覆盖四个取舍分支）；`vision._detect_slots` 与 `tools/replay.py` 共用同一份，不再各写一遍

### S2 判分导出（功能 4）

**目录规则**（`20260825_163203` 只是示例，实际是 `%Y%m%d_%H%M%S`）：

- 依然全部落在 `screenshots/` 下，每批任务一个时间戳目录，命名 `YYYYmmdd_HHMMSS`
- 时间戳取**点击「开始答题」的那一刻**，与截图的时间无关
- **每点一次开始 = 一个新目录**；同一次任务内的 暂停 / 断线重连 / 继续 都追加到同一个目录，不新建
- 目录创建与「保存判分截图」**解耦**：现在 `_shot_dir` 只在勾了 `save_result_screens` 时才建；V4 改为记录目录必建（由 `save_session_records` 控制，默认 true），截图开关只决定里面有没有 `截图/` 子目录
- **空批次清理**：目录在点开始时立即创建；`题目与答案.md` / `.xlsx` 在第一题落笔时才生成；若整批 0 题就停止，结束时**只删除这个空目录**（不碰任何历史目录）
- 存量 600+ 个旧时间戳目录不动，S1 的 replay 夹具直接读它们

```
screenshots/20261120_164612/
├── 截图/                  # 仅在开启「保存判分截图」时出现
│   └── 001_164821.png …
├── 题目与答案.md
└── 题目与答案.xlsx
```

- `core/exporter.py` → `SessionExporter(dir)`：`add(record)` / `finalize()`
  - markdown **增量追加**（每题立刻落盘，崩溃不丢）
  - xlsx 用 openpyxl 一次性写：`序号 | 时间 | 题型 | 题干 | 我的选择 | 正确答案 | 是否一致`
  - 判分页没抓到正确答案时该列留空，**不猜**
- 钩子：图片进 `截图/`；题目与判分结果同时 `exporter.add`
- 参数新增 `save_session_records`（默认 true）
- 验收：真机 3 题 → 结构与内容正确、md 与 xlsx 一致、Excel 打开无修复提示；单测覆盖 多选/判断/正确答案缺失

**完成态（2026-11-24）**

- **表结构按用户要求收窄为 5 列**：`序号 | 时间 | 题型 | 题干 | 正确答案`（原计划的「我的选择」「是否一致」两列去掉）——“我的选择”本来就是外部 AI 给的答案，不用记；Excel 只为复习时一眼看到正确答案 → 补丁 3 按复习需要再加一列「答案内容」
- 选项正文只进 markdown：光有“正确答案 A,C”而没有选项内容，复习时无法理解。xlsx 侧只做单元格换行 + 题干列宽 80 + 冻结首行，不做美化 → 补丁 3 起末列也带答案对应的选项正文
- `core/exporter.py`（166 行）+ `tests/test_exporter.py`（15 条）+ `tests/test_records.py`（7 条）
  - `split_question()` 剥题型标签，白名单 `单选|多选|判断|填空|问答|不定项` 限定，`[1] 下列…` 不会被误判成题型
  - markdown 逐题追加；**xlsx 每题整表原子重写**（临时文件 + `os.replace`），不依赖“结束时才写” → 崩溃不丢表、与 md 永远一致
  - 主表被 Excel 占用（Windows 拒绝替换）→ 自动改写到 `题目与答案_占用中.xlsx`，后续题继续写它，不逐题撞主文件
  - 未装 openpyxl → 只写 md 并提示一次；题干超 32000 字符 → 截断并标注（Excel 上限 32767）
- 跨轮拼接：`_handle_question` 提交前把题干/题型/选项存进 `_pending_record`；判分页 `_record_result()` 补上正确答案后落盘并清空
  - 判分页没有对应答题页记录时（中途启动、人工插手）**照写一行**，题干填占位：宁可不完整也不把正确答案错配到上一题的题干上
  - 导出异常只记日志，绝不打断答题流程
- 目录分层：`screenshots/<%Y%m%d_%H%M%S>/`（点开始那一刻）+ `截图/` 子目录（仅勾截图时）；`RunConfig.save_records` 对应参数 `save_session_records`，默认 true
- 空批次：`_finish_export()` 先 `rmdir` 空的 `截图/`、再 `rmdir` 任务目录；`rmdir` 只在空目录上成功 → **有内容的目录与 600+ 历史目录一律不动**
- 验收：**61 tests OK / 0.50 s**；离线演练（真实夹具题干 + 假 App 跑同一套落盘路径）产物归档在 `_snapshots/v4-s2-export/sample/`，md 与 xlsx 三题一致、第 2 题正确答案留空、空批次目录被清理
- **与计划不符**：真机 3 题验收尚未执行（需要用户手动点“开始答题”配合），代码侧验收已闭环

**补丁 1：真机 10 题答案全空（2026-11-24）**

真机首跑就暴露：题干/题型/时间都写进了表，**「正确答案」整列为空**。两层原因，各自修法：

1. **OCR 把「正确答案：」与字母切成两个检测框**。实机 1080x2310 上标签 x 80–301 / y 1285–1328、字母 x 340–369 / y 1290–1323，而原实现只在**单个框内**找标签后的字母 → 永远 None。
   - `core.state._letters_beside_label()`：同视觉行右侧（纵向重叠 ≥ 半个行高、x 在标签右侧半个行高内）优先，其次紧接的下一行且与标签左对齐（≤ 15% 标签宽）；只认纯字母框，`B:错误` 这类选项行不会命中
2. **孤立单字符被检测模型漏检**。实机 10 张里有 1 张（`005_141631`）页面上答案 C 明明存在，整页 OCR 的 18 行里就是没有那个框。
   - `vision._correct_answer(frame, ocr_lines)`：整页取不到时，按 `core.state.answer_label_band()` 算出标签行区域（左留 1 行、上留半行、右留 6 行、下留 1.6 行），裁出来重认
   - **倍数试错非常关键**：同一张图实测原尺寸 1x 得到 `['正确答案：C']`，2x 得到两个框（也能取），**3x/4x 只剩标签（失败），6x 又恢复**。倍数对检测的影响非单调，所以按 `(1, 2, 3, 6)` 依次试、首个取到即停；正常页面整页 OCR 就成，这一段不执行
- `automation._one_round` 改用 `_correct_answer(frame, ocr_lines)`；`_extract_correct_answer(lines)` 保留（无 frame 的场合与旧测试不变）
- 验收：同一批 10 张真实判分页离线重算 **10/10 提取成功**（改之前 0/10）；总断言 61 → **70 条**（新增相邻框 6 条 + 重认区域 4 条）
- 存量影响：`screenshots/20261124_141353/` 那批的 md/xlsx 仍为空，需重跑或做回填（回填可行：截图名 `NNN_` 就是 `answered` 编号，与记录 `index` 一一对应）→ 已由补丁 2 回填

**补丁 2：回填工具与存量批次答案补全（2026-11-24）**

补丁 1 只管往后新写的批次，已经落盘的 `screenshots/20261124_141353/` 仍是空答案。用工具按截图重算回填，不必让用户重跑：

- `core.exporter.SessionExporter.rewrite(records, created=None)`：整体重写 md + xlsx（`add` 是追加，回填必须能覆盖）。`created` 传原任务目录的创建时间，表头不会被改成当前时间；空列表仍不落盘
- `tools/backfill_answers.py`：
  - `parse_md()` 把已有 md 解析回记录 —— 题干与选项正文只有 md 里完整（xlsx 五列不含选项）
  - 截图文件名 `NNN_` 的序号即记录 `index`，逐题读图重算，走与产品完全一致的 `VisionMixin._correct_answer`
  - **默认只填空白、不覆盖已有答案**（`--force` 才覆盖），避免把好数据刷坏；`--dry-run` 只报告不写盘；`--list` 列出各批次的空答案数
  - numpy / PIL / vision 惰性导入：只解析 md 的调用与单测都不加载 OCR
- 实测：该批 10 题 **10/10 回填**（B / B / C / A / C / B / B / C / B / B，005 仍靠标签行 1x 重认救回）；表头创建时间保持 `2026-11-24 14:14:27`；md 与 xlsx 行数一致（11 行 = 表头 + 10 题）
- 验收：总断言 70 → **81 条**（`tests/test_backfill.py` 9 条 + `rewrite` 2 条）

**补丁 3：加一列「答案内容」（2026-11-24）**

只有字母还不够：复习时看到「正确答案 B」还得翻 md 找选项正文。xlsx 末尾加一列，把答案字母展开成选项原文：

- 表头变 6 列：`序号 | 时间 | 题型 | 题干 | 正确答案 | 答案内容`（列宽 36）；「我的选择」「是否一致」仍不记
- `core.exporter.answer_content(record)`：从记录的 `options` 按答案字母取正文 —— 答 B → 「错误」；多选按字母顺序用「；」拼接（`A,C` → `编译型语言；用 JVM 运行`）；**字母顺序跟「正确答案」列保持一致，不重排**
- 选项文本缺失时写「（未识别到选项文本）」；答案为空的题两列一起留空
- **派生而不存储**：内容在落盘时从 `options` 拼出来，`SessionExporter.add` / `rewrite` 的调用方与 `_record_result` 都不用改；md 也没动（选项本来就在题干下面）
- `tools/backfill_answers.py --rewrite-only`：表结构变了要回写旧批次，但答案已经回填过、不能再跑一遍 OCR —— 新增这个模式不读图，只按 md 重解析后整体重写
- 实测：`screenshots/20261124_141353` 重写后 **11 行 × 6 列**，答案内容依次为「错误 / 30天 / 信贷业务的审批 / 优于 / 《现金管理业务授权书》 / 信息技术部 / 必须登载……业绩 / 行党委 / 持有效身份证件…… / 指定用途贷款……」
- 验收：总断言 81 → **88 条**（`answer_content` 6 条 + `--rewrite-only` 1 条）

**补丁 4：列序对调 + 表头改名（2026-11-24）**

- 「答案内容」与「正确答案」对调，字母列改名为「正确选项」：`序号 | 时间 | 题型 | 题干 | 答案内容 | 正确选项`（列宽 36 / 14 随之对调）
- 目的：复习视线先落在中文答案上，字母退到最后一列做回查锚点
- 改动面极小：`HEADERS` / `COL_WIDTHS` / `_write_xlsx` 的行序 + 两处测试列号；派生逻辑不变，`--rewrite-only` 一句命令把旧批次换成新表头
- md 未动（`**正确答案：B**` 仍是自然表述；改它会牵动 `parse_md` 的前缀匹配与回填判定）
- 实测：该批重写后 11 行 × 6 列，末两列如「错误 | B」「30天 | B」
- 验收：88 tests OK（列号断言更新，条数不变）

### S3 OCR 换 RapidOCR（功能 2）

#### 0 步实测（已完成 2026-11-24）

联网装 `rapidocr-onnxruntime 1.4.4` + `onnxruntime 1.19.2` + `pyyaml`（`--no-deps` 复用已有
`opencv-python-headless`）；模型由 wheel 自带，无需下载。44 张真图（10 判分页 + 34 历史截图）对比：

| 引擎 | 加载 | 平均耗时 | 判分页答案与 paddle 一致 |
|---|---|---|---|
| paddle（cls=False） | 3.3s | 675ms | 10/10 |
| rapid（cls=True） | 0.5s | 2212ms | 9/10 |
| rapid（cls=False） | 0.4s | 1763ms | 9/10 |

- 冷启到首结果 rapid ≈ 4.3s vs paddle ≈ 10s（快 2.3 倍；早期「快 7 倍」只算了构造函数，口径已修正）
- 稳态同分辨率（1080×1920）rapid 慢 **3.4 倍**（2280ms vs 660ms），耗时随像素近线性
- 唯一不一致的 `005_141631` 是 paddle 返回 None、rapid 直取 C → **这一题 rapid 更好**
- 34 张历史图里仅 2 张是标准答题页，其余两引擎都判空 → 选项识别质量靠 3.0b 金标补证
- 关掉 cls 省 20% 且判定无差异 → 默认 `use_cls=False`

完整表格与安装踩坑见 **`docs/S3_OCR_SPIKE.md`**；探针脚本 `tools/spike_ocr.py`。
- 结论：RapidOCR 可作默认引擎，但需补「答题页金标」与「区域裁剪提速」两件事（金标已于 3.0b 补齐）

#### 3.0b 答题页金标对照（已完成）

- 素材：`screenshots/` 110 张全是判分页，改从 `screenPNG/`（52 张）人工筛出 13 张答题页，再剔除遮挡/只露一项的，最终 **9 条金标**落 `tests/fixtures/gold/answers.json`（8 计分 + 1 `partial`；子目录不能放顶层，否则被 `load_fixtures()` 当 OCR 夹具校验）
- 工具：`tools/check_gold.py <rapid|paddle> [--mode full|vision|band]`，指标 `letters`（字母集合）+ `q_head`（题干滑窗相似度）
- 结果（字母命中 /8，补丁前）：`full` 5-6、`vision` 6-6、`auto`（不足 4 字母补竖带）**rapid 8 / paddle 7**
- `auto` 口径已作为产品默认合入 `_parse_page`（见 3.2），故 `--mode auto` 移除，`vision` 即产品路径
- 题干相似度两引擎全部 1.000 → 20 字指标已饱和，**差异不在 OCR 文本**
- 关键发现：竖带单独 OCR 能稳定读出 ABCD，是 `_parse_page`「字母连续≥2 即提前返回」的**门槛**把竖带跳过了
- 验收：已追加进 `docs/S3_OCR_SPIKE.md` §5

#### 3.1 `core/ocr/` provider 抽象

- **已完成**：新建 `core/ocr/{__init__,base,paddle_engine,rapid_engine}.py`。协议是
  `OcrEngine.ocr(frame, cls=False) -> [(box, (text, score)), ...]`——**扁平**一层，比 Paddle
  原来的 `result[0]` 嵌套少拆一次；`core.ocr.base.text_lines()` 统一取 `(box, text)`
- `core.ocr.get_engine(params)` 按 `params.ocr_engine` 选引擎（`paddle` 默认 / `rapid`），
  按名字缓存实例、失败缓存异常；`reset()` 供测试与强制刷新。顶层 `ocr_engine.py` 降为
  薄壳，`ocr_app` / `automation` / `vision` 的 import 一律不改
- 适配器只管差异：`paddle_engine` 压平嵌套并扫描 `paddle_models/{det,rec,cls}`；
  `rapid_engine` 归一 `[[box, text, score]]`、按 `upscale` 放大后还原坐标、扫 `models/rapid`
  三个 onnx。`use_cls` / `upscale` / `model_dir` 全走 `params.ocr_engine_options`
- 消费点全部改吃扁平结构：`vision._ocr_frame`、`ai_bridge` 的 AI 页面读数、
  `tools/{replay,check_gold,spike_ocr}`（后两个不再各留一份引擎适配，核对口径与产品同源）
- `params.json` 加 `ocr_engine` + `ocr_engine_options`；`ocr_app._write_params` 改为 merge
  原文件，界面不管的手调项保存时不再被抹掉
- 单测 `tests/test_ocr_provider.py`（19 条，假 impl / 假 builder，不加载真模型）
- 验收：**139 tests OK**（120 + 19）；金标 rapid 8/8、paddle 7/8、`--mode full` 仍 5/8
  （与两刀补丁后完全一致，说明抽 provider 没改识别质量）；`params.ocr_engine` 切
  rapid / paddle 双向实跑通（`_build/check_switch.py`，证据见 §8 台账）；默认值仍留 `paddle`

#### 3.2 区域裁剪提速（关键）

- 整页识别是 3.4 倍慢的主因；答题页的底栏/水印区、判分页的选项区都不必识别
- **竖带调用门槛——已完成**（3.0b 实测的现成收益）：`VisionMixin._parse_page` 的提前
  返回条件从「字母连续≥2」改成「按题型比数量」（判断题 2、其余 4），不够就跑竖带
  取更优解；规则下沉到 `core.band`（`expected_slots` / `options_complete` / `prefer_new`），
  `tools/replay.py`、`tools/check_gold.py` 与 App 共用同一份。金标 rapid 6/8 → **8/8**、
  paddle 6/8 → 7/8；判断题不多跑竖带，齐 4 个就直接返回，正常页面零额外开销。
  不改这里，后面裁 ROI 也补不回被截断的字母
- **末行探针——已完成**（容五选一）：凑满 4 个也只当下限，再用 `core.band.probe_tail_slot`
  裁一条一行高的条带（末行 + 0.5 行距）重认，读到已有字母之外的字母才重扫整条竖带；
  判断题不探。金标上无新增误报（命中/分支不变），成本 rapid ~720ms/页、paddle 18~60ms
  （`_build/probe_cost.py` 实测），这 720ms 并入下面一条的降本
- **竖带直读降本——已完成**（改了结论）：原设想「竖带只跑 det / 缩图后再识别」被实测否证——
  rapid 的 det 用 `limit_side_len=736`(min)，输入面积只由**宽高比**决定（736×736·h/w），
  缩图/补白都不改面积，补白还会丢字母（ABCD→ABD/AB/BD）。真正贵的是长题的「三档都只读到
  一个字母却跑满三档」：1440×3200 的题实测 17.9s → **8.7s**（-52%），靠 `pick_band_slots`
  的新参 `known`：全屏一个选项都没有时，竖带也只读到一个槽位就收手，等滚动后的下一帧
- **帧级 OCR 缓存——已完成（计划外）**：主循环与 `_wait_and_submit` 都是 0.5s 一轮的轮询，
  同一帧重识别只会得到同一批行却要付 2s 以上。`vision._ocr_frame` 按「最近使用」缓存四份
  （竖带/标签行这类局部识别不会挤掉全屏），实机一次 1419ms → **17ms**
- `core/ocr/roi.py`：落成**区域识别的公共入口**（`crop` / `shift_lines` / `ocr_region`），
  竖带与标签行共用，「裁完忘加偏移」不再靠各自的记性；**不做「按状态猜整页 ROI」**：
  实测上段 80% 判分页答案 10/10→6/10、上段 70% 只剩 1/10，裁 45% 高度也只省 18%（det 面积
  由宽高比定、rec 只认检出框），详见 `_snapshots/v4-s3-motion-cache/report.txt`
- 验收（实测口径）：金标 `vision` rapid 8/8（不变）、paddle 7/8（不变）、`full` 5/8（不变）；
  产品路径补竖带页面 5.0~6.1s、超长题 8.6s；单图 ≤1200ms **未达成**但 2026-11-25 已决定
  **接受现状**（真机 10 题 26~32s/题，15s 是固定等 AI，OCR 不是瓶颈）

#### 3.3 bench 与纯净 venv 冒烟——已完成，结论：paddle 可以卸载，速度缺口在 rec 不在 det

- `tools/bench_ocr.py`（新增，16 单测）：双引擎同口径跑金标（直接复用 `check_gold.parse_like_vision`
  与竖带补读，量到的就是产品路径），输出文本行数/选项数/解析成功率/耗时 + `difflib` 逐行 diff；
  `--rapid-limit` 扫 det 档位、`--log/--json` 留档（中文不经 PowerShell 管道，避开 GBK 乱码）
- `core/ocr/rapid_engine.impl_kwargs` 暴露 `use_cls` / `limit_side_len`（映射成 `det_limit_side_len`），
  `tools/check_gold.make_ocr(name, options)` 可覆盖单个旋钮；**默认值不动**（仍 736）
- 实测（`_snapshots/v4-s3-bench/`）：paddle 加载 3.34s、7/8、19.9 行、1147ms/题、全屏 1140ms；
  rapid 加载 0.59s、**8/8**、18.4 行、3492ms/题、全屏 2336ms
- 档位曲线（640/512/448/320 全部 8/8）：中位 2350 → 1732/1906/1882/1824ms；对整页近乎空操作，
  对补竖带页面 **5343~6403 → 3967~4538ms**；要不要在打包时降到 448/640，等真机跑一轮再定
- **真机 A/B 已做（10 张判分页，1080×2310）**：736 中位 1578ms、640 1484ms、448 1491ms，
  三档文本**逐行完全相同**；448 并不比 640 快，说明判分页的钱全在 rec，det 档位近乎空操作，
  **默认仍 736**——竖带才是 det 放大，要降也只该降竖带（单引擎实例暂不分档，留观察）
  - **第二轮补正**：首版离线复算把 PNG 当 BGR 读（`cv2.imdecode`），“通道 0 是 R”的
    水印判定因此失效、蓝色控件被抹白，行数少了一半。翻回 RGB 重跑 20 张（10 判分页 +
    10 题目页）：题目页 736/640/448 中位 **1323/1497/1324ms**、判分页 **1724/1833/1914ms**，
    文本仍 0/20 页有差异。**根本原因是 1080 的短边已大于任何档位**（`limit_type=min`
    只放大不缩小），整页三档是同一张图——所以任何档位都不可能改变整页耗时或文本，
    真正吃档位的只有 87px 宽的竖带。
- **取证开关（为下一轮真机）**：参数 `save_question_screens` + UI「保存每题题目截图（排错用）」，
  存成 `q003_HHMMSS.png` 与判分截图同目录（`q` 前缀区分）；「页面状态」日志尾部加
  `，耗时 1578ms`（命中帧缓存时 `0ms（帧缓存）`）；启动多打一行 `>>> OCR 引擎：rapid {…}`，
  真机 A/B 靠它对齐口径。上一轮 10 题暴露出「选项正文漏识别」，判分页对不上，只能靠题目页截图定死
- **真机第二轮（10 题，取证开关全开）——三类丢字已修**：题目页截图 + 耗时日志直接定死了
  三个真 bug，均落在像素/几何层，与 OCR 引擎无关：
  1. **孤儿 A**（q003）：A 的字母框没被识别，剩下的 `A:df -h` 因 x0=221 落在竖带外
     被划进题干区，选项 A 空着发给 AI（答错）。修：`quiz_parser._fill_orphans`——
     题干区里以 `X:` 开头、纵向正对该槽位的行认领回空选项（槽位路径同样适用）
  2. **前缀残渣**（q001/q004/q006）：题库正文自带 `D:NTFS` 这种前缀，OCR 又把字母框
     与正文读成一框（`D.. D:free -m`、`．D：所有人都可访问`），只剥一次不够。
     修：`_clean_option_text` 反复剥前缀 + 削掉夹在中间的孤立点号；`.NET` 这类点开头
     的真实文本不受影响（单测封住）
  3. **短选项被当水印**（q006 C）：`C:无输出` 只有 196px 宽，窄于 `band_wide_ratio`，
     回填时按“水印窄框”丢掉文本。修：自带字母前缀的窄框保留文本
  4. **判分页答案在屏外**（q006）：`正确答案：A` 被切在屏幕下沿之外，整页 OCR 与标签行
     重认都取不到。修：`automation._reveal_correct_answer`——读不到时下滚一屏重读（
     只在缺失时发生，约 +2s），判重指纹仍用滚动前的行，不会把一页算成两题
  - 验收：真机 10 页回放（`_build/replay_q.txt`）**10/10 页选项文本全部齐全**
    （修复前 q003 A 空、q006 A/C 缺、D 行全带残渣）；金标 rapid 仍 **8/8**、题干相似度 1.000；
    单测 **196 tests OK**（+9）
- **AI 侧：裸字母答案读不出（11-25 真机「信创/达梦」）**：AI 只回了一个 `C`，整页 OCR
  连续四轮都没检出（页面明明写着 C），而每轮都把同一题原样重发，对话越堆越长。
  - 定死：不是尺度问题——同一张 AI 页面截图 1x/1.25x/1.5x 都能读出 `C`，**2x 反而读丢**；
    也不是几何问题（选项行、追问气泡都在，只少那一个孤立单字符）。结论：det 对孤立
    单字符召回不稳，靠调参救不回来
  - 修法（`ai_bridge` / `automation`）：① 本轮读不到就不再原样重发，改为**换问法**——
    追加 `AI_RETRY_TIP`（“请只回复一行，格式如：答案：C”），让答案带上词头，稳定命中
    `AI_PAGE_ANSWER_WORD_RE`；② 同一题连续 `AI_ANSWER_MAX_MISS`(3) 次仍失败就**自动停止**，
    免得把对话堆到无法收拾；③ 失败时把 AI 页面存成 `ai###_HHMMSS.png`（复用题目截图开关），
    下次真机再失败就有现场可查——这次就是靠用户手动截图才看清
  - 顺手修：已按 Esc 停止后不再补做一次失败识别（`_wait_ai_answer` 末尾加 stop 判断）
  - 验收：真机页面截图回放（`_build/replay_ai.txt`）——原图 1x 读到 `C`、改成「答案：C」
    读到 `C`、空页面存图成功；金标 **8/8** 无退化；单测 **205 tests OK**（+9）
- **选项文本三处漏网（11-25 第三轮真机 20 题）**：这一轮 AI 侧零失败（20/20 首轮就读到答案，
  换问法/早停都没触发），但 40 页回放里攒出三处选项文本问题，全是 `_clean_option_text` 的行首
  噪声集太窄：
  - `·B：显示当前操作系统的名称`（q004）、`·B:列出所有包含'ssh'的进程`（q020）——竖带字母旁
    的**中点**没被剥；`". D:RHEL`（q010）——引号 + 点 + 空格没被剥。旧字符集只有 `.。．:：`
  - 修法：抽出 `OPTION_NOISE`（点号 + 中点 `·•・` + 引号 `"'“”‘’`）同时喂给 `LEAD_JUNK_SPACE_RE`
    与 `LEAD_JUNK_PREFIX_RE`；**`-` 故意不收**（选项正文常以 `-rwxr-xr-x`、`-l` 开头）
  - 题干尾巴：A 字母框漏识时整行 `A:存放用户主目录` 落进题干区，被 `_fill_orphans` 认领回选项后
    题干里仍留一份（q017，会带进导出）。新增 `_strip_option_tail`：只削**带字母前缀**的题干末尾行，
    且要求剥离点位于原长一半之后（宁可漏削，不误伤题面）；`parse_question_page` 改为薄包装
  - 题面残缺可见化：q005 的 A/D 都是 `conf`、q015 的四个选项都是 `txt`（**存档截图目视与 OCR
    转储一致，是题面自己的渲染残缺，不是我们读丢**）。新增 `_note_option_texts`：比较前先削掉
    首尾噪声符号，去重后只剩一种就在日志里写“本题只能靠 AI 推断，可能会答错”，免得以后只看到
    一个莫名其妙的错答
  - 验收：两轮真机共 40 页离线回放，`JUNK` 从 4 处 → **0 处**，只剩 q005/q015 两处题面自身的
    重复文本（正好会被新提示点到）；`q017` 题干已干净；单测 **214 tests OK**（+9）；金标 rapid
    **8/8**、相似度 1.000
- **选项行距拟合崩塌 + 三类行首残段（11-25 第四轮真机 5 题）**：5 题 4 对 1 错，唯一错题
  Q1（多选「互联网账号管理」，我方 ABC / 标答 ABD）不是 AI 的问题，是**选项文本整段错位**：
  该页每项折两行，OCR 只认出 `A.`（y=735）与 `D.`（y=1436），`B` 被读成裸字母（无点，不算前缀）、
  `C` 的字母框整个丢失——旧代码只在 **≥3 个前缀行**时拟合行距，只有两点时走「间隔众数」，
  仅有一个间隔 698px 就当成了行距（真实约 233），`y_origin` 跟着算成 55.5（真实 753），
  缺失的 B/C 槽位落到 A/D 头上，四个选项全都错一位（`A` 变成「理细则》执行 岗位调动…」）
  - 修法：`len(ys_pairs) >= 3` → `>= 2`（两点拟合等价于「y 差 ÷ 字母序号差」），
    只剩一个前缀行时才用默认行距
  - 字母框被读成标点后残段留在行首：`：正确`（q003）、`，要求用户单独查看SDK隐私政策`（q002）
    → 新增 `LEAD_PUNCT_RESIDUE_RE`，**只收全角标点**（ASCII 的 `.` 与 `-` 可能是正文：
    `.NET 框架`、`-rwxr-xr-x`，都有单测护着）
  - 字母框与正文首字连读：`B.集` 让选项成了「集中展示SDK名称和处理规则 集」→ 新增 `_append_text`，
    ≤3 字的残段若已在这段正文里就跳过，长片段不动
  - 题干开头的全角右括号（q005 的 `］`）：`_clean_qline` 的收尾括号字符类补上 `］〗」`
  - 验收：**221 tests OK**（+7，含一条用真机 11 个 OCR 框造页的 q001 几何回归，同时断言
    四个选项文本与点击行间距 160~300px）；金标 rapid **8/8**、相似度 1.000；全存档 **75 页**
    审计 `EMPTY`/`JUNK` 全 0，只剩 q005/q015 两页题面自身重复；本轮 5 页全 `ok`
  - 待办：修复后的**真机复验**还没跑（这一拍是离线回放验收），下一轮看 Q1 这类页面选项是否齐整
  - 判分页复核（用户指出：**红色底色 = 作答时真正选中的选项**）：Q1 的判分页只有 **D** 是红的，
    而 AI 答案是 ABC —— A/B 同在 y=752 这一行点了两下（第二下反选掉 A），C 又落在 D 行。
    所以“只选上 D”与截图/日志完全对得上，也反证了上面的行距崩塌
  - 由此补两道兜底（`automation`）：① `_note_option_rows`——两个选项的点击坐标几乎重合就
    当场告警（“本题可能只点中一行”）；② 同行不再点第二下（`_same_row_tapped`），免得静默反选
    （判据 `config.SAME_ROW_X/Y = 60/40`）；③ `作答对比` 后多一行“实际点击的字母是 …”，
    因为 AI 的字母不等于屏幕上真选中的（`_last_tapped` 与 `ctx['tapped']` 共享同一个 dict）
  - 验收：**225 tests OK**（+4：重合告警、不同行不告警、同行跳过、隔行不跳）；金标 rapid **8/8**
- **短选项被当成水印窄框丢文本（11-25 第五轮真机 5 题）**：5 题 4 对 1 错，错题 Q5 的多选
  标答 `ABCD`、我答 `ABD`——`退休返聘人员` 这 6 个字 OCR 明明读到（x228~523、y1192），
  但因为**没有字母框**（C 那个框根本没被识别）走了“缺失字母回填”分支，而该分支只给
  宽度 > 0.30×屏宽（324px）的行带文本，295px 差 29px 就被当成水印丢掉 → 选项 C 成空、AI 少答一个
  - 修法：回填候选的宽度判据加一条“正文列里的行（`x0 > band_right`）直接算宽”，
  水印窄框的筛选只对竖带内的行（`band_extra`）生效。正文列本来就过了 `is_noise`，不必再用宽度兜
  - 另一个不对称：已前缀行附近的内容行归属（`内容行就近归属` / `_options_from_slots`）
    从来不看宽度，所以 A/B 的 296px 短文本一直好好的，只有“缺字母”的那一行会中招
  - 验收：真机本轮 5 题回放 q005 的 C 已恢复为 `退休返聘人员`，四个点击行 823/985/1217/1380 互不相同；
    **226 tests OK**（+1 条 q005 几何回归：295px 正文行 + C 字母框全丢）；金标 rapid **8/8**；
    全存档 **80 页**审计 `EMPTY` 全 0（旧两页 `JUNK` 是 `4=读权限` 这类合法数字选项误报，
    `DUP` 只剩 q015 题面自身残缺）
  - 本轮另两件观察：① 第一轮 5 题的点坐标 753/916/1079/1242 全部互不相同，上一拍的行距修生效；
    ② Q3 首轮 AI 答案还在生成（三次重试都读到上一题的 `A` ），现有“换问法重发”兜住了，第二次
    读到 `答案：C`，最终答对
- **判断题制度细节题：工具链无错，AI 两次都答“正确”（11-25 第六轮真机 5 题）**：5 题 3 对 2 错，
  两个错题（q001 “应急操作手册应在变更实施后 30 个工作日内完成更新”、q005 “外包应急处置原则
  包括逐级汇报”）题面与选项都完整、点击落点也对（判分页红底正是 A），错在 AI 不知道该行
  细则：标答都是“错误”，AI 两次都选了“正确”。
  - 可观测特征：**错题集中在判断题 + 涉及具体数字/名单/原则清单**；日志中 `作答对比：我方 A /
    正确答案 B，不一致`，而 `选项坐标` 全不相同、无“几乎重合”告警
  - 本轮唯一工具侧小毛病：q003 的选项读成 `.正确`（字母框残影），不影响作答，但会污染
    导出题面与发给 AI 的文本；新增 `LEAD_DOT_CJK_RE` 只削“点后紧跟中文”的行首点，
    `.NET 框架` 这类正文点后是英文，不受影响
  - 验收：**228 tests OK**（+2：`.正确`/`．错误` 削掉、`.NET 框架` 保留）；金标 rapid **8/8**、
    相似度 1.000；全存档 **85 页** `EMPTY` 全 0、`DOT` 全 0（其余 3 页标记与上一拍完全一致：
    两页是 `4=读权限` 这类合法数字选项误报，一页是 q015 题面自身残缺）
  - 未做（需拍板）：把本组已确认的标答或同机构相近题作为上下文一起发给 AI（q004 的标答
    “分级处置/协同合作/快速响应/加强防范”正好能否定 q005 的“逐级汇报”）；这会改变发问内容
    长度与 Prompt 语义，不由单方面决定
- 原理更正（3.2 文档写错）：`Det.limit_side_len=736` 是 `limit_type=min`——**只放大不缩小**，
  1440×3200 预处理成 1984×896 后 det 原样吃下；整页的钱花在 rec（1.8~1.9s，随行数涨），
  竖带才是 det 放大（87px → 22816×736 = 16.8M px）
- 纯净 venv（无 paddle）：`tools/ocr_smoke.py` 22 行 OK；`_build/pure_app_check.py` 默认 params
  窗口 1.91s、预热失败（`No module named 'paddleocr'`）而 app 不崩；`--rapid` 窗口 0.35s、
  预热 0.7s、`ocr_ready=True`
- 验收：解析成功率 ✅ 8/8 vs 7/8；单题耗时 ❌ **3.05x**（rec 固定成本，降 det 救不了）；
  纯净 venv ✅；`main.py` ✅ 能起
- **默认值已翻（3.4 前置做完）**：`params.json` 的 `ocr_engine` 与 `core/ocr/__init__.py` 的
  `DEFAULT_ENGINE` 同时改 rapid；实测默认参数下 `engine_name()`=rapid、窗口 0.46s、预热 0.5s、
  实例是 `RapidEngine`、`ocr_ready=True`，`screen-1` 认出 15 行；未知引擎名也回落到 rapid，
  写 `paddle` 仍能显式回退（需装了 paddleocr）

#### 3.4 onefile 单文件打包实验（功能点 2 的硬验收）——已完成，结论：可以走

背景：V3 最终放弃 PyInstaller 是 **paddle 时代**的结论——`paddleocr` 的隐式依赖链要逐一补
`--collect-all Cython/skimage/imgaug`、`--hidden-import pyclipper/shapely/lmdb/rapidfuzz/imghdr/distutils`、
`--copy-metadata imageio/opencv-python-headless`，仍卡在 OCR 模型加载，onefile 更不可行。
换 RapidOCR 后依赖面只剩 `onnxruntime + numpy + Pillow + opencv-headless + 3 个 .onnx 数据文件`，
上述补丁清单全部不适用，因此**本轮重新验证单文件发布**。

- 已新增 `tools/build_smoke.py`（onefile + excludes + `--add-data` 收模型与样图）与 `tools/ocr_smoke.py`（只依赖 rapid 的冒烟入口）
- 实测（先于 3.1/3.2 跑，因为在旧引擎下就能结论）：构建 38.1s、**85.9MB**、干净目录 `rc=0`、
  `engine=rapidocr-onnxruntime 1.4.4`、`load=0.70s ocr=4.10s lines=22`、冷启墙钟 **7.2s**、无残留
- 验收四条全部达标（< 100MB / < 15s）；**paddle 时代「打包出来跑不起来」在 rapid 下不复现**
- 关键参数：`--copy-metadata rapidocr-onnxruntime onnxruntime`（否则 frozen 里版本变 `unknown`）；
  `--add-data` 保留原文件名，资源要按目录扫描取
- 后续：3.1/3.2 完成后用同一脚本复验一次（引擎变了要重跑），并作为 S9 全应用打包的基线
- 翻默认值后复验（3.3/3.4 前置）：构建 60.7s、**85.9MB**、干净目录 `rc=0`、
  `load=0.69s ocr=3.98s lines=22`、冷启墙钟 6.8s、无残留——与翻默认值前一致
  （`EXCLUDES` 已把 paddle 链排除，exe 里本来就没它）

#### 3.5 S3 阶段小结：六轮真机之后，解析侧零已知缺陷

S3（OCR 换 RapidOCR）从 3.0 到 3.3 的六轮真机跑下来，**每轮都按“工具链缺陷还是 AI 知识错”
二分定因**，只有前者才动手：

| 拍 / tag | 真机轮次 | 结果 | 定因与去向 |
|---|---|---|---|
| `v4-s3-real-run2-fix` | 第二轮 10 页 | 10/10 页选项文本齐全 | 三类丢字（漏识字母 / 残渣 / 窄框）：解析层修复 |
| `v4-s3-ai-answer-miss` | AI 页面截图 | 换问法后读到 `答案：C` | AI 侧裸字母：det 对孤立单字符召回不稳 → 换问法 + 早停 + 存证 |
| `v4-s3-option-text-clean` | 第三轮 20 题 | 18 对 2 错 | 2 错为 AI 知识错；解析侧 `JUNK` 4 → 0 |
| `v4-s3-row-fit` / `-b` | 第四轮 5 题 | 4 对 1 错 | 行距拟合崩塌（解析，已修）；同行点两下反选（已兜底） |
| `v4-s3-short-option` | 第五轮 5 题 | 4 对 1 错 | 短选项被当水印窄框丢文本（解析，已修） |
| `v4-s3-dot-residue` | 第六轮 5 题 | 3 对 2 错 | 两错皆 AI 制度知识错；解析侧只修行首点残渣 |

- **解析侧已知缺陷 0**：六轮暴露的解析问题全部修复且都有回归测试（**248 tests**），最近两轮
  真机没有出现新的解析类缺陷。全存档审计覆盖 1125 的 **11 批 176 张**：`EMPTY`/`JUNK`/`DOT`/
  `DUP`/`GAP` 全 0，只剩 **2 处 `NOCORRECT`**——130850 / 133121 两批的 `006_*.png` 判分页，
  `正确答案：X` 被切在屏幕下沿之外（一张整行在屏外、一张只露半行）。静态回放读不到属预期，
  真机由 `automation._reveal_correct_answer` 下滚一屏再读兜着：后 5 批的 `题目与答案.md` 里
  “未识别到正确答案” **0 处**（同两批当时的 md 还各有一行空答案，正是那个兜底补上的）
- **剩余错题全部落在 AI 对银行制度的了解上**（判断题涉及具体数字/名单/原则清单）→ 工具链
  修不了；“把本组已确认标答作为上下文一起发”的方案**用户已否决**，不再投入
- **口径已固定**：判分页**红底 = 作答时真正选中的选项**、绿底 = 标答；日志里的“我方 X”只是
  程序以为点了什么，两者不一致时看“实际点击的字母是 …”那行
- **遗留挂账（不追）**：单题 ≤1200ms（det 面积由宽高比定，四条路已实测否证）→ 接受现状；
  AI 页面孤立单字母召回不稳 → 换问法兜底；`paddle` provider 保留到 S9 才删
- 本拍（`v4-s3-closeout`）收尾两件：① 五选一宽容——`quiz_parser` 新增
  `_extend_tail_options`，末位选项字母框丢了但正文还带 `E:` 前缀时按前缀补槽位（否则会被
  就近归属并进 D 或直接丢弃），`MAX_OPTION_LETTERS=8` 统一字母上限；② 审计工具固化——
  `tools/audit_screens.py` 取代每拍临时写的 `_build/auditN.py`，口径一次定死

#### 依赖与打包注意

- `requirements.txt` 增 `rapidocr-onnxruntime==1.4.4`、`onnxruntime==1.19.2`、`pyyaml`；**不装 `opencv-python`**（与 `opencv-python-headless` 会互相覆盖 `cv2`）
- 模型放 `models/rapid/`（从 wheel 的 `rapidocr_onnxruntime/models/` 复制 det/rec/cls 三个 onnx，约 15MB），代码走 `ocr_model_dir` 显式传入 → 打包路径可控、用户可换模型
- `tools/` 必须**无 `__init__.py`**：加它会让根目录常规包 `tools` 遮蔽 paddleocr 自带的 `tools` 包，`import paddleocr` 直接崩（S2 补丁 1 踩过，已回退）

### S4 core 分层 + Session 门面

- Mixin 全部去化：`Session(adb, params, hooks)`，`hooks = {on_log, on_stats, on_frame, on_state}`
- **依赖注入 Adb** 是关键收益：`FakeAdb` 回放录制 png 序列 → `tests/test_session_fsm.py` 能在无设备下跑通 5 题全流程
- 过渡期留约 50 行 `ocr_app_tk.py` 适配器，S5 完成后删除
- 验收：FakeAdb 全流程单测通过、真机 5 题行为与 S3 一致、旧 Tk 仍可启动

### S5 Qt/QML 外壳（功能 1 + 6a 显示端）

| 步 | 内容 |
|---|---|
| 5.1 | `QQmlApplicationEngine` + `Main.qml` 空壳；窗口尺寸/置顶记忆 |
| 5.2 | `Theme.qml` 单例（4 套主题平移）+ 组件库 `Card / NavRail / PrimaryButton / ToggleRow / SlimSlider / StatusPill / LogPanel` |
| 5.3 | `PreviewItem(QQuickPaintedItem)`：numpy → `QImage`，QPainter 直接画叠加层（不走 PIL） |
| 5.4 | 四页：设备 / 答题 / 日志 / 设置；参数双向绑定 + 800ms 防抖写回 |
| 5.5 | 删 Tk 全套 + 80 行 QML 框选器顶上；`main.py` 切 Qt |

MAA 观感固定参数：底色 `#1A1A1C`、卡片 `#26262A` 圆角 8、主强调 `#4A9EFF`、左 72px 图标导航、内容区 16px 间距、日志等宽字体、状态胶囊。首版保留系统原生标题栏（自定义边框在 DPI 缩放下坑多，留 V4.1）。

验收：冷启首帧 < 1.5s；真机 5 题全流程；参数重启保留；叠加层能显示 OCR 框 / 选项竖带 / A-B-C 槽位 / 点击点 / 判态文字。

#### 5.1 空壳实测（`v4-s5-qt-shell`，2026-11-26）

- 依赖：`PySide6==6.8.3`（完整包，含 `PySide6_Addons` / `PySide6_Essentials` / `shiboken6`），
  装进现有 3.9.13 venv，**473.4 MB**（其中 Qt WebEngine 161.8 MB，S6 直接可用，不必二次装包）；
  `requirements.txt` 加一行、`requirements-full.txt` 同步四个包
- 新增 `ui/` 包（三个 .py + 一个 .qml）：
  - `ui/settings.py`（120 行）**不 import Qt**：几何还原/钳制/离屏回中/类型容错都是纯数据规则，
    无显示环境下就能单测；写盘只 `update` `ui_window` 一个键（与 Tk 的 `_write_params` 同口径，
    两个外壳交替启动互不抹键）
  - `ui/app.py`（101 行）：`QGuiApplication`（不用 QApplication，少带 QtWidgets）+ 引擎载入
    `ui/qml/Main.qml`；QML 路径按 `__file__` 定位、打包后优先 `sys._MEIPASS`；关窗时
    `aboutToQuit` 写回几何（最大化时存 `normalGeometry`，不把铺满屏的尺寸记成窗口大小）
  - `ui/qml/Main.qml`（52 行）：`ApplicationWindow` 空壳，1180×800 / 最小 960×620、底色
    `#1A1A1C`、系统原生标题栏（计划已定，自定义边框留 V4.1）
- 入口：`main.py` 从 10 行扩到 34 行，`--qt` 起 Qt 空壳、**默认仍走 Tk**，两条链路并存到 S5.5；
  `--qt` 分支在 import 任何项目模块前设 `CLEANHELPER_QT_SHELL=1`
- 踩到的坑：`config.py` 一 import 就调 `SetProcessDPIAware()`（Tk 时代为防模糊），这会让 Qt 的
  `SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)` 失败并刷警告、高 DPI 下窗口尺寸失真。
  修法：仅当 `CLEANHELPER_QT_SHELL != "1"` 时才调那条旧 API
- 发布同步：`tools/sync_release.py` 的 `SOURCE_DIRS` 加 `ui`、`SYNC_EXTS` 加 `.qml`
  （`--check` 报 4 个待同步文件，同步后发布目录含 `ui/qml/Main.qml`）
- 实测：QML 载入 **0.99s**（首启，冷盘）/ **0.56s**（二次）；首启居中 → 关窗写
  `ui_window={"x":370,"y":116,"w":1180,"h":800}` → 二次启动回到原位，其余 17 个键一个不少；
  Tk 默认入口回归正常（预热 0.6s）；**413 tests OK**（+18：几何记忆 13 + QML 冒烟 5）

#### 5.2 主题与组件实测（`v4-s5-theme`，2026-11-26）

- 新增 10 个文件（1025 行）：`ui/theme.py`（27，主题键归一化，不 import Qt）、
  `ui/qml/Theme.qml`（103，singleton）、`ui/qml/qmldir`（1，声明 singleton）、
  `components/` 七个：`Card`(29) / `NavRail`(97) / `PrimaryButton`(50) / `ToggleRow`(81) /
  `SlimSlider`(95) / `StatusPill`(46) / `LogPanel`(91)；`Main.qml` 从 52 行扩到 253 行
- **"4 套主题平移"落成深色版**：MAA 的固定参数（`#1A1A1C` / `#26262A` / 圆角 8 /
  `#4A9EFF`）与 Tk 的浅色基座互斥，只能二选一。取深色基座 + 4 套中性色倾向与强调色：
  `ink` 即 MAA 原参（默认）、`taupe` 暖棕 `#C08A5A`、`graphite` 冷灰去饱和 `#9AA6B2`、
  `green` 墨绿 `#4CAF7D`。**键名与顺序不变**（测试与 `ui_widgets.THEME_ORDER` 逐项比对），
  `params.json` 的 `ui_theme` 不需要迁移；语义色 `ok/warn/error` 四套共用
- **颜色只存一份**：色值仅在 `Theme.qml`，Python 侧只管"哪些键合法"（`theme.py`）；
  两侧同口径兜底——`theme.normalize` 与 `Theme.setKey` 都在非法键时回落 `ink`，
  否则 params 里一个拼错的键会让所有 `Theme.*` 变 undefined、整页失效
- 组件口径：全部 `QQuickItem` 派生、不订阅 QtWidgets；`PrimaryButton`/`SlimSlider` 用
  `Controls.Basic` 保留键盘焦点与 pressed 语义；`LogPanel` 每行一个 delegate（不可见不实例化），
  `maxLines` 满了成批 `remove` 而非逐行删，`append/lineAt/dump/clear` 对外是函数接口
- `Main.qml` 本拍是"NavRail + 组件预览页"：四页在 5.4 落地，先用预览页把 7 个组件与
  4 套主题摆到真机上验收（点右上色点换主题，只改内存不写盘，写回留给设置页）
- 踩到的坑（3 个真坑）：
  1. **导航图标空白**——`▭ ✎ ≡ ⚙` 在雅黑里没有字形，回退字体也没有，四个图标位全空；
     改用 `Segoe MDL2 Assets` 码位（E8EA/E70F/E8A5/E713），组件留 `iconFont` 属性便于换矢量
  2. **RowLayout 按 implicitWidth 分配**——`SlimSlider` 的 implicitWidth=360 让"延时"卡吃掉
     大半宽度、"选项"卡被挤到 140px 且开关画出界；两卡加 `Layout.preferredWidth: 0` 后均分
  3. **QQmlComponent 的 GC 连带**——`comp.create()` 的无 parent 对象随 component 一起被删，
     测试里 `obj.deleteLater()` 撞 "C++ object already deleted"；必须留住 component 引用
- **首帧预算**（新增挂账）：windows 平台 QML 载入 **1.29s（热）/ 1.58s（冷）**，仍在 1.5s 线内
  但已接近。分解（`QGuiApplication`/`QQmlEngine`/合计）：
  `min` 0.03/0.004/**0.70**、`+Controls` 0.72、`+Layouts` 0.70、`两者都加` 0.72、**`Main.qml` 1.29**
  ——空 Window 基线就吃掉 0.70s，Controls 与 Layouts 各只加 0.03~0.05s（删掉不值），
  差的那 0.55s 是 7 个组件的编译与实例化；`QSG_RHI_BACKEND` 换 d3d11/opengl/software
  无可见收益（1.26~1.42s）。冷启超线属 PySide6 的 DLL 冷读 → **S5.5 打包阶段复测**，
  5.4 起用 `Loader` 按页懒加载压首屏
- 验收：**425 tests OK**（+12：主题归一化 6 + QML 6）；金标 rapid 8/8 相似度 1.000；
  审计 `--last 2` 40 张七项全 0；4 套主题各一张真机截图；发布目录同步 12 个文件
  （含无后缀的 `qmldir`，`SYNC_NAMES` 新增）后从 `release/` 跑 `--qt` 正常（1.32s）

#### 5.2b MAA 浅色主题（`v4-s5-theme-light`，2026-11-26）

- 新增第 5 套主题 `light`：**白卡 `#FFFFFF` + 浅灰底 `#F4F4F6`**，强调色仍 `#4A9EFF`
  （MAA GUI 的 Light 主题口径）；前 4 套深色的键名、顺序、色值一字未动，`light` 追加在末尾
- **语义色随底色变**：浅底上亮绿/亮红对比不足 3:1、字会糊，所以 `light` 在 palette 里覆盖
  `ok #1B7F4B` / `warn #A9640F` / `error #C22F27`（白底 4.7~5.2:1）；深色四套不写这三个键，
  直接走 `Theme.ok` 的常量兜底 —— 既不重复色值，也不让状态含义随主题漂移
- **Tk 侧没有 `light`**：`apply_theme("light")` 实测静默回落 `taupe`（不崩），S5.5 删掉 Tk 后
  这个差自然消失。因此 `theme.THEME_ORDER` 是 5 个、`ui_widgets.THEME_ORDER` 是 4 个，
  测试口径从"键集合完全相等"改成"前 4 个就是 Tk 那 4 个，追加项不得与他们撞名"
- 预览页色点改**双层**（外圈主题底色 + 内圈强调色）：`light` 与 `ink` 的强调色都是 `#4A9EFF`，
  单层色点在深色底上根本分不出哪个是浅色主题
- 顺带修一个被浅色暴露的老问题：`PrimaryButton` 禁用态背景是中性 `pillBg`，但文字仍是白字
  +`opacity 0.55`，浅色下就是白底白字（几乎不可见）；改成禁用时文字 `muted` 且不透明，
  深色也跟着变清楚（禁用语义从"半透明蓝"变成"中性灰"）
- 踩到的坑（2 个）：
  1. **`QScreen.grabWindow(winId)` 抓到切换前的旧帧**：连拍 ink/light 两张逐像素相同，
     而 `themeName` 已变、探针读到的 `NavRail.color` 也已是 `#ffffff`；改用 PIL `ImageGrab`
     抓屏幕矩形（按 `devicePixelRatio` 换算）才拿到真实帧。**看图前先读像素**（本次靠区域
     均值 `253,253,253` 才确认导航栏其实是白的、不是渲染问题）
  2. **`QQmlEngine.singletonInstance` 需要 uri**：走目录 import 的 singleton 没有 uri，
     传 `""`/路径/`file://` 都不对；测试里改用 `QQmlComponent.setData` + baseUrl 落在 qml 目录
     + `import "."`。写成绝对 URL 时 `isReady()` 是 False 但 `errors()` 为空，极难查
- 验收：**427 tests OK**（+2：浅色调色板 / light 的 Qt 独有性）；金标 rapid 8/8、相似度 1.000；
  审计 `--last 3` **50 张**七项全 0；release 同步 4 个文件后 `--qt` 起得来（1.68s）、
  Tk 默认入口预热 0.5s；五套主题的真机图见证据目录

#### 5.2c 浅色设为默认 + 色点重排（`v4-s5-theme-light-default`，2026-11-26）

- **默认翻到 `light`**：三处一起改才生效——`ui/theme.DEFAULT_THEME`（归一化回落）、
  `Theme.qml` 的 `current` 初值（没注入参数时的兜底）、`Theme.setKey` 的非法键回落；
  `params.json` 的 `ui_theme` 也同步写 `light`，双击即浅色
- **色点顺序**按“浅色优先”重排：`light → ink → taupe → graphite → green`。`THEME_ORDER`
  从此是**展示顺序**，不再承担“与 Tk 平移”的契约；迁移契约单独放进 `theme.TK_KEYS`
  （4 个键），`tk_keys()` 返回它。测试口径随之从“前 4 个相等”改成“Tk 的 4 个都在 +
  Qt 多出的恰好是 light”
- **Tk 会把默认值写坏**（本拍发现的真风险）：`ocr_app` 存盘用的是 `apply_theme()` 的返回值，
  而 Tk 不认识 `light` 会回落 `taupe`——用户只要开过一次 Tk，`params.ui_theme` 就变成
  `taupe`，Qt 下次启动不再是浅色。改法是把“请求键”与“生效键”分开：`_ui_theme_param`
  （落盘用，可以是 `light`）/ `_ui_theme`（Tk 内部用，必在 `THEMES` 里）；`ui_panels`
  换色时两个一起更新，`THEMES[self._ui_theme]` 这类下标因此不会 KeyError
- 顺带纠正：`ink` 的注释从“默认”改成“深色原味，S5.2c 起默认改为 light”；`ui/app._load_theme`
  的 docstring 同步成“回落 light”
- 踩到的坑（release 复验三连，都在同一段脚本里）：
  1. **子进程输出接管道会挂死**：Tk 拉起 adb/scrcpy，它们继承 stdout，父进程 `terminate()`
     后管道仍不关闭，读端一直等到超时（本拍真卡了 180s）。改成写文件 + 轮询，
     收尾 `taskkill /F /T`
  2. **重定向到文件时 stdout 走 locale（GBK）**：按 UTF-8 读会得到替换字符，关键字匹配不上；
     给子进程加 `PYTHONIOENCODING=utf-8`
  3. 依然要 `-u`（被 kill 时缓冲区里的行会丢）
- 验收：**431 tests OK**（+4：默认是 light、顺序、Tk 回落、QML 初值）；金标 rapid 8/8、
  相似度 1.000；审计 `--last 3` **50 张**七项全 0；默认首屏实拍为浅色（`themeName`
  “MAA 浅色”、窗口色 `#f4f4f6`），5 个色点逐点取像素复核 `light → ink → taupe →
  graphite → green` 两图一致；Tk 开一次后 `params.ui_theme` 仍 `light`（请求 `light` /
  生效 `taupe`），点色点切到 green 落盘同步；release 同步 5 文件后 `--qt` 1.67s、Tk 预热 0.83s

#### 5.3 预览画布（`v4-s5-preview-canvas`，2026-11-26）

- **几何同源、光栅各写**：`core/overlay.py` 开头那句“PIL 画 PNG 留档、QML 预览用 QPainter
  重画，不必写两套逻辑”，到这一拍才真正落成代码——抽出 8 个纯函数
  （`line_widths` / `band_box` / `ocr_polylines` / `slot_rows` / `slot_label_pos` /
  `click_marker` / `label_layout` / `dashed_segments`），PIL 与 QPainter 都调它们，
  只有最后一步的像素落笔各自做。`render_overlay` 行为不变（`test_overlay` 9 条仍绿）
- **numpy → QImage 不转 PIL**：`QImage(bytes(arr.data), w, h, arr.strides[0], fmt).copy()`。
  两个必须项：非连续数组（切片/转置）先 `ascontiguousarray`，否则按行跨度读出来是斜的；
  必须 `copy()`，否则 bytes 释放后花屏。灰度帧扩成 3 通道，RGBA 走 `Format_RGBA8888`
- **跨线程只排信号**：`setFrame()` 任意线程可调，内部 `frameReady.emit(QImage, dict, str)`，
  连接用 `Qt.QueuedConnection` 回到 GUI 线程的 `_apply_frame()` 再 `update()`——
  QQuickItem 只在 GUI 线程被摸
- **坐标口径**：叠加层一律按**原图像素**画（`translate` + `scale`），2px 线 / 18px 点击半径
  与 PIL 同义；只有文字用屏幕像素（固定 10px），因为原图 12px 缩到 240 宽预览只剩 3px
- **抗锯齿开关归一处**：`setRenderHint(Antialiasing, bool(self.antialiasing()))`。产品路径
  默认开（缩小时 1px 线不断），测试临时关掉以便与 PIL 逐像素对齐
- **像素对齐的负面结论（写进代码注释，别再试）**：给 2px 笔整体补 1 格能让整数坐标的槽位线
  IoU 从 0.32 升到 0.95，但真实数据的点击点是浮点坐标（如 1241.5），同一补偿把它从 0.81
  拉到 0.33——PIL 与 QPainter 对浮点坐标的取整规则本就不同，**不存在统一偏移量**。
  真实数据优先，所以不补；只保留两处确定正确的对齐：矩形用闭区间（PIL 含右/下边）、
  线条用 `SquareCap`（PIL 是方头，`FlatCap` 会让每段虚线短 1px）
- **QML 布局**：`Main.qml` 重写为 NavRail + 左组件页 + 右侧常驻 272px 竖屏预览栏
  （`Layout.maximumHeight: width * 2400 / 1080` 锁比例、`clip: true`）；无帧时居中显示
  “等待设备画面”，有帧时脚注显示 `1080x2310 · other`
- **注册时机**：`qmlRegisterType(PreviewItem, "CleanHelper", 1, 0, "PreviewItem")` 必须在
  `engine.load()` 之前，放在 `ui/app.py` **模块级**（测试里的 `import ui.app` 也会触发）
- **预览线程**：`ui/preview_source.PreviewSource` 后台 5fps（`PREVIEW_INTERVAL_S = 0.05`）
  连续 `screencap`，失败退避 1s、连续 3 次退出；30fps 目标由画布侧保证，抓帧慢不阻塞 UI
- 不扩展 `hooks.on_frame` 契约：S4 的回调只给 `(frame, role)`，debug 几何本来就只在离线
  replay 里拼装（`info["_debug"]`），Tk 实时预览也只显示帧不画叠加层。所以 `debug` 做成
  `PreviewItem` 的可选入参，留给 S5.4 接线
- 验收：**455 tests OK**（431 + `tests/test_preview_item.py` 24 条）；金标 rapid **8/8**、
  相似度 1.000；审计 `--last 3` **50 张**七项全 0；真机窗口实拍（右侧预览出现真机判分页
  4/80%/错1/积分+4，`frameSize` 1080x2310 与参考帧一致、本征区域 268x600 唯一色 5978、
  MAE **7.2**）；性能 numpy→QImage **3.37ms** + 画到 272x604 **5.30ms** = **8.67ms**
  （三次复测 8.03 / 8.67 / 9.88ms），对 30fps 预算 **33.3ms** → PASS（最差 14.98ms；
  画到原尺寸 11.13ms）；两路径 IoU：合成整数坐标 ocr **1.0000** / click 0.4476 /
  band 0.4748 / slot 0.3229（内缩竖带 band 0.5581 / slot 0.3219），真实页 ocr 0.8828（题）
  与 0.8870（判分）、band 0.4834 / 0.4794、click 0.8091——band 与 slot 是 2px 虚线，
  错开一格 IoU 就掉一半，这两个数不代表几何错误，
  整数坐标下 OCR 框 11200/11200 像素完全重合才是“几何同源”的铁证；release 同步 5 文件后
  `--qt` 首跑 **11.05s**（QML 缓存冷：新 `Main.qml` + 新注册类型首次编译，不是退化）、
  复测 **1.26s / 1.99s**，预览连接 **1.87s / 2.61s**，Tk 预热 **0.56~0.61s**

#### 5.4 四页（`v4-s5-four-pages`，2026-11-26）

- **参数真相不在控件里**：页面被 `Loader` 切走就销毁，所以状态全搬到三个 QObject——
  `ParamsModel`（13 个受管键 + 主题 + scrcpy 勾选）、`LogModel`（800 行上限）、
  `DeviceModel`（列表 / 选中 / busy / 连接），由 `ui.app.bind_models()` 挂到根上下文
  （`Params` / `Logs` / `Devices`）。**`setContextProperty` 不接管所有权**：返回值必须由
  调用方活到退出，否则模型被 GC、QML 那边拿到的是 null——实测漏接时的症状就是一串
  `Cannot read property 'xxx' of null`，且不崩、只是每句绑定都失效，很难第一次就看出来
- **单向拉取 + 单向写回**，不用 `value: Params.xxx`：用户拖一下滑条就把绑定打断了（绑定
  被赋值后失效），所以页面用 `pull()`（`Component.onCompleted` + `Connections { onChanged }`）
  把模型值压回控件，控件回调只写模型；每处回填都带等值判断，否则 TextArea 会把光标弹回开头
- **800ms 防抖 + 原子写**：单发 `QTimer` 每次 setter 重启，到点读-改-写 + `.tmp` +
  `os.replace`，**只写受管 13 键**，`ocr_engine` / `ui_window` 这类手调键原样保留；
  越界值（如 999）保留原值不回写，认不出的值进 `_invalid` 写入时跳过——与 S5.2c 的
  “归一化回退值不得回写”同一条纪律
- **`Loader` 按页懒加载**：`Main.qml` 只留 NavRail + Loader + 常驻预览栏，`source` 换成字符串
  才会编译那一页；首帧只编译设备页，实测 **1.16~1.21s**（S5.2 组件预览页时代 1.29s 热 /
  1.58s 冷，2.36s 那次是改了 QML 后的冷缓存首跑）。S5.2 的组件预览页整份删除，
  七个组件的实例化断言改由 `test_qt_shell.ThemeAndComponentsTest` 直接编译组件文件保证
- **设备页**：`DeviceModel.refresh()` / `connectTo()` 走 `qt-device` 工作线程（adb 是子进程，
  `devices -l` 要 1.3s、连接还要多跑几次 shell 与 scrcpy）；日志用 `_note_requested` 信号
  转回 GUI 线程再写（LogModel 不许跨线程改）；连接成功发 `serialSelected`，`ui/app.py`
  收到后 `preview_source.switch(serial)`——只改目标并叫醒线程，由线程自己重挑设备
  （为什么不能 `stop()` 再 `start()`，见下面的排查结论四）
- **答题页**：prompt 是唯一“每次敲键都写回”的控件，正好吃 800ms 防抖；两个运行按钮
  **故意禁用**——`start_automation` 还要求 AI 标定三项（页面 ROI / 输入框 / 发送键），
  框选器排在 S5.5，现在放一个能点但只会报错的按钮比禁用更糟
- **日志页**：进页面先按 `Logs.lines` 铺一遍，之后靠 `appended` / `cleared` 追；
  行数上限从 `Logs.maxLines` 读，与 `LogPanel` 的默认值同源（测试断言两个数字相等）
- **设置页**：5 个滑条（3000~60000 / 200~10000 / 50~3000 / 200~10000 / 1~200）+ 5 个开关 +
  5 个色点；点色点写 `Params.themeKey` → `Main.qml` 的 `Connections` 把它转成 `Theme.setKey`，
  800ms 后落盘 `params.ui_theme`；置顶开关走 `topmostChanged` → `_rebuild_native()`
  （重建用的标志里必须带标题栏四个 hint，见排查结论三）
- **两个真机才暴露的布局坑**（offscreen 与单测都发现不了）：
  1. 日志页的 `Loader` 只分到 575px，预览栏涨到 485——`RowLayout` 会把富余宽度分给**没声明
     上限**的那一列，而日志页内容（一个 `LogPanel`）的隐含宽度只有 323。修法是给预览列
     显式 `minimumWidth/maximumWidth: 272`，四页实测 788 / 272 一致
  2. 配色卡用 `Row` + 手算 `(parent.width - 间距) / n`，差几个像素第五个色点就被卡片右缘
     切掉（实拍可见）。改用 `RowLayout` + 每个委托 `Layout.fillWidth`，宽度交给布局均分
- **排查结论一：`Repeater` 委托的 QObject 父对象是 None**。只有 `parentItem` 指向容器，
  `findChildren(QObject)` 整批看不见（设备页 6 个 scrcpy 开关“消失”就是这么来的，
  实际 `count=6` 且 `itemAt(0)` 非空）。测试里的按类型捞控件必须走 `childItems()` 递归
- **排查结论二：真窗口下不能用 `QTest.qWait` 驱动翻页**。`qWait` 把事件循环握在自己手里，
  一旦某次重绘/布局没回来，Windows 5 秒就判「未响应」，而且 GIL 被占着连看门狗线程都
  跑不动（八秒看门狗一次没触发）。验收改成**从进程外部驱动**：`SetCursorPos` +
  `mouse_event` 点导航栏、`IsHungAppWindow` 判定、PIL `ImageGrab` 截屏——四页逐页
  `未响应=False`，产品路径从未卡过（`main.py --qt` 里没有 `qWait`，也没有 `grabWindow`）
- **排查结论三：`setFlag` 重建原生窗口会把标题栏一起丢掉**（用户报的「最大化最小化
  关闭按钮都没了」）。QML `ApplicationWindow` 的 `flags()` 里**不含** `WindowTitleHint /
  WindowSystemMenuHint / WindowMinMaxButtonsHint / WindowCloseButtonHint`，
  `setFlags(window.flags() | Qt.WindowStaysOnTopHint)` 把这套标志原样回灌，重建出来的
  窗口在 Windows 上 `WS_CAPTION / WS_SYSMENU / WS_MINIMIZEBOX / WS_MAXIMIZEBOX` 四个位
  **全为 0**。更麻烦的是 `_apply_state` 也走这条路：`window_topmost` 一旦是 true，
  **每次启动**都丢标题栏。修法：`_WINDOW_CHROME` 四个 hint 每次重建都补齐；顺序也改成
  先 `setFlags` 再 `resize/setPosition`（重建会把刚设的几何抹掉），并回补最大化状态。
  实测（进程外部读 `GWL_STYLE`，同一构建只差一个开关）：修前 `topmost=on` 得
  `0x-69FC0000`（四按钮全无），修后与 `topmost=off` 完全一致 `0x-69310000`；运行中连切
  三次置顶，样式、几何（1180x800）、置顶位每次都正确，`IsHungAppWindow` 全程 False
- **排查结论四：换设备不能在 GUI 线程 join 预览线程**。`_follow_device` 原来是
  `stop(timeout=1.0)` → `set_serial` → `start`，而预览线程可能正卡在一次 `adb screencap`
  里，于是设备页点「连接」后 GUI 线程最多停 1 秒（外部 300ms 量法命中 2/60 次）。
  改成 `PreviewSource.switch()`：只改目标 + 置 `_wake` 事件，线程在下一个循环自己重新
  `_attach`；顺带修掉「线程自己退出后 `start()` 因 `_thread` 不为 None 而永不重启」
  （判断改用 `running`）。实测（真窗口 + 100ms `QTimer` 打点，接线顺序与 `run()` 一致）：
  283 次 tick、**最大间隔 125ms**（首跑 110ms）、超过 300ms **0 次**，scrcpy 正常弹出
  （`--stay-awake --turn-screen-off --max-fps 60 --video-bit-rate 16M`），
  `IsHungAppWindow=False`
- 验收：**490 tests OK**（+35：`test_qt_models.py` 18 条 + `test_qt_pages.py` 12 条 +
  `test_qt_shell.py` 3 条 + `test_preview_item.py` 2 条）；
  金标 rapid **8/8**、题干相似度 1.000；审计最近 3 批 **50 张**七项全 0；真机实拍四页
  （设备页列出 `PCT_AL10 / 46HDU19821003257`、6 个 scrcpy 开关按 `params` 勾上 4 个、
  右侧预览 1080x2310 真机画面；答题页 prompt 与 params 同源、两按钮禁用；日志页 2 行 +
  800 行上限；设置页 5 滑条 / 5 开关 / 5 色点）；逐页点击 `IsHungAppWindow` 全 False；
  真机连接 headless 复验 `1080x2310 / 密度 480`、scrcpy 参数 `--stay-awake
  --turn-screen-off --max-fps 60 --video-bit-rate 16M`、设备设置 `svc power stayon usb` 成功；
  退出时 `ui_window=(370,116,1180,800)` 落盘、18 个键一个不少

- **S5.5a 框选器 + 自动化接线**（Qt 侧先行，Tk 尚未删）：
  - 新增 `ui/qml/CaptureOverlay.qml`：全屏无边框置顶 `Window`，`MouseArea` 画橡皮筋
    （红虚线 + 半透明填充 + `宽 × 高` 读数），`pointMode` 时改为点一下取点，
    `hint` 显示操作说明，Esc 取消
  - 新增 `ui/capture.py`：`CaptureController` 四个信号（`regionPicked` / `pointPicked` /
    `cancelled` / `note`），把 QML 的**逻辑像素**乘 `devicePixelRatio` 换成物理像素
    （`pyautogui` / `mss` 要的是屏幕物理坐标）；反向拖拽自动归一、跨度 < 8 视为误触
    按取消处理、关闭后的迟到提交直接丢弃
  - 新增 `ui/automation_model.py`：`AutomationModel` + `AutomationHooks`。标定队列
    （页面 → 输入框 → 发送键 → 滚动位）由 `_advance()` 串起来，任一环取消就整队清空；
    `start()` 四项前置检查（上一轮未退 / 未连设备 / 标定不全 / 勾了自动滚动却没设
    滚动位）都只记日志、不进运行态；线程收尾靠 `_work()` 的 `finally` 发 `_finished`
    复位 `running`，`stop()` 只置 `stop_event`，这样"停止"不会假放行下一次启动
  - `ui/device_model.py` 新增 `service()`：自动化和设备页必须共用同一个 `AdbService`
    ——serial 挂在实例上，另起一个会拿到没有 serial 的空壳
  - `ui/app.py`：`ShellModels` 加 `capture` / `automation`；`LogRelay` 把工作线程的
    `note` 排队回 GUI 线程再写 `LogModel`；启动时后台线程 `core.ocr.warm_up()`；
    `keyboard.add_hotkey("esc")` 做全局停止（覆盖层与主窗口都抢焦点，只有系统级
    钩子兜得住）；退出时 `aboutToQuit` 停自动化、卸钩子
  - `ui/qml/pages/QuizPage.qml` 重写：运行控制卡（连接 / 状态 / 标定三个 `StatusPill`，
    运行中显示"已答 N 题"与 serial）+ 外部 AI 标定卡（一键标定 + 四项单项标定，未齐时
    摘要走 warn 色）+ prompt 卡（`fillHeight`）；S5.4 那两个"故意禁用"的按钮已通电
  - **排查结论五：QML `Window` 的半透明会失效**。`color: "#40000000"` 首帧正常，
    一拖拽整屏就变亮；换 `color: "transparent"` + 内部半透明 `Rectangle` 更彻底
    （完全不暗）。可靠做法是 `color: "#000000"` + Python 侧 `window.setOpacity(0.4)`
    ——Windows 分层窗口的原生不透明度，与 Tk 的 `attributes("-alpha", 0.3)` 同一机制，
    拖拽重绘不影响
  - **排查结论六：一个进程只能有一种 Qt 应用对象**。`test_capture` / `test_automation`
    起初用 `QCoreApplication`，跑到 `test_preview_item` 再建 `QGuiApplication` 时
    进程直接崩（`EXIT 3221226505` / `0xC0000409`，输出停在 `test_antialias_on_still_draws`）。
    两个新测试统一改 `QGuiApplication` + `QT_QPA_PLATFORM=offscreen`
  - 验收：**511 tests OK**（+21：`test_capture.py` 8 条 + `test_automation.py` 11 条 +
    `test_qt_pages.py` 用 3 条替换 1 条）；金标 rapid 8/8、题干相似度 1.000；审计最近
    3 批 **50 张**七项全 0；真机真实鼠标从 (300,300) 拖到 (900,800) 得
    `_roi=(300,300,900,800)`，截图可见 40% 黑遮罩 + 红虚框（标注 600 × 500）+ 绿提示条；
    标定链路 `(200,200,900,700)` / `(400,500)` / `(500,600)` → `calibrated=True`；
    无设备时 `start()` 只记日志、`running=False`；**本机 `adb devices` 为空，任务级
    真机验收与冷启复测留到 S5.5b**

- **S5.5b 切默认入口**（Tk 全套删除，`main.py` 只走 Qt）：
  - 删 9 个 Tk 模块：`ocr_app.py` / `ocr_app_tk.py` / `ui_panels.py` / `ui_widgets.py` /
    `gui_selectors.py` / `calibration.py` / `device.py` / `vision.py` / `ai_bridge.py`，
    连带删 `tests/test_tk_shell.py` / `tests/test_ai_bridge.py`（两者只测薄壳委托与转交）
  - `main.py` 30 行：直接 `from ui.app import run`；`--qt` 保留为兼容参数——旧快捷方式
    带着它启动不报错，但不再把它传给 `QGuiApplication`；依赖缺失时给可执行的 pip 提示
    并返回 1，而不是抛 `ImportError` 后一闪而过
  - `config.py` 删掉 `SetProcessDPIAware` 与 `CLEANHELPER_QT_SHELL` 判断：Qt 自己会设
    per-monitor v2，先调旧 API 反而让它的 `SetProcessDpiAwarenessContext` 失败并刷警告
  - `ui/theme.py` 去 Tk 常量（`TK_KEYS` / `tk_keys()`）；`ui/app.py` 不再 setdefault
    `CLEANHELPER_QT_SHELL`，首帧日志补 `flush=True`（冷启验收要靠管道读这一行）
  - `tools/backfill_answers.py` 改走 `core.vision.Vision`：`_LogCollector` 接 `on_log`
    并挂 `recoverer.logs`，`recover_one` 调 `ocr_frame` / `correct_answer`（单测仍用 mock）
  - `tools/sync_release.py` 的 `SOURCE_FILES` 收成 11 项（删掉 9 个 Tk 文件）
  - 顺带清掉 11 处"Tk 还在"的过时陈述（`ui/__init__.py` / `app_state.py` /
    `core/session.py` / `core/vision.py` / `core/hooks.py` / `core/aibridge.py` /
    `ui/qml/Theme.qml` / `tests/test_ocr_roi.py` / `tests/test_parse_page.py` /
    `tools/backfill_answers.py` / `tools/check_gold.py`），历史沿革一律表述为"Tk 时代"
  - **排查结论七：子进程 stdout 走管道时按 locale 编码**。`subprocess(... encoding="utf-8")`
    读 `python main.py` 会得到 `[qt] QML ???? 1.22s`，匹配不到"QML 载入"，看起来像
    "进程没出首帧"。给子进程 `env=PYTHONIOENCODING=utf-8` 才对
  - **排查结论八：`readline()` 在子进程一声不吭时永久阻塞**。验收脚本必须挂看门狗
    （超时只 `proc.kill()`）；`taskkill /T /F` 会卡住或拒绝访问，不能用来收尾
  - 验收：**497 tests OK**（511 − 14）；金标 rapid 8/8、题干相似度 1.000；审计最近
    3 批 **50 张**七项全 0；`import` 级残留 0 条；冷启首帧 **1.70s**
    （`[qt] QML 载入 1.22s`）/ 热启 **1.25s**（0.73s），`--qt` 兼容路径 1.29s；
    真机 `connected=True`、`46HDU19821003257`、`1080x2310 密度 480`、预览出帧、
    设备页与答题页实拍正常；release 目录残留的 9 个 Tk 文件一并删除

### S6a 提取 / 站点 / 稳定判定（纯逻辑层）

**为什么拆两拍、且先做这一半**：WebEngine 是 S6 里唯一会改变"启动路径 /
测试环境 / 包体积"的变量（本机 `Qt6WebEngineCore.dll` **147.3 MB**，加 4 个
`.pak` 共 12 MB，再加独立的 `QtWebEngineProcess.exe` 子进程），让它独占一拍
才测得干净；提取层与判定层是纯函数，能完全离线回归，而且 S6b 的验收标准
（连问 5 题 5/5、平均等待 < 8s）本身就以它们为前提。反过来先做浏览器页的话，
S6b 会同时引入"新的渲染进程"和"新的判定逻辑"两个未知数。

- 新增 `core/answer/`（4 个文件，零第三方依赖，不 import Qt）：
  - `extract.py`：四层提取——L1 显式答案取**最后一个**匹配、L2 整行只剩
    字母取**最后一行**、L3 被预处理吃掉（`**B**` → `B`、`### 答案：B` → L1）、
    L4 行内提及。候选必须**全部**落在本题选项里，含越界字母整条作废；四层
    全败返回 `None`。判断题按选项文本识别（先否定后肯定，"不正确"里含
    "正确"），字母规则兜底
  - `sites.py`：8 个站点的选择器表（Kimi / DeepSeek / 豆包 / 通义千问 /
    智谱清言 / 腾讯元宝 / 文心一言 / ChatGPT）；`normalize_sites` 坏一条丢
    一条、全坏退回内置表；`pick_site` 按 id 取、找不到取第一个
  - `wait.py`：`AnswerWaiter` 稳定判定——无停止键 + 发送键可用 + 文本长度
    连续 2 次不变（0.6s 静默），不早于 0.8s，硬上限 20s；`probe` 抛异常
    按"仍在生成"处理，绝不误判稳定
- **与 S6 原规则的两处偏离**（理由写在 docstring 与测试里）：
  - L4 不实现裸 `B.`：`B. 继承` 既可能是答案也可能只是复述选项，文本上
    不可区分；只认 `选项 B` / `选 B` 这类有引导词的写法
  - L4 增加两个否定判据：出现 `A. 封装` 这类**列举**、或 `A 和 B` 这类
    **并列**就整层放弃。"选项 A. 封装、B. 继承"只出现一次引导词，
    光数提及会误判成只提到 A
- 语料 `tests/data/ai_replies/cases.json` 27 条（构造，`source` 字段标注
  来源）；S6b 真机跑完后由 tools 从 `logs/ai_replies/` 导出替换，测试不改
- 新增测试 57 条：`test_extract` 26 / `test_ai_sites` 17 / `test_answer_wait` 14
- 本拍**不改动运行期行为**（没有一处 import 接进 `Session` 或 UI），
  真机验收随 S6b
- 验收：**554 tests OK**（497 + 57）；语料 **27/27 = 1.000**（要求 ≥95%），
  6 条负例全部未猜出；等待时间模拟（回复就绪 → 收工）：2.0s→2.70s、
  5.0s→5.70s、9.0s→9.60s、18.0s→18.60s

### S6b 内置浏览器（功能 3）

> S6a 已落地纯逻辑层（上一节）；本节剩下的 WebEngine 部分排进 S6b。选择器目前是首版候选，S6b 逐站真机校准后回填。

**存储与登录**：`QWebEngineProfile(persistentStoragePath=%LOCALAPPDATA%\CleanHelper\webprofile)` → cookie/localStorage 落盘，重启免登录。首启页列出 Kimi / DeepSeek / 豆包 / 通义千问 / 智谱清言 / 腾讯元宝 / 文心一言 / ChatGPT，点击即导航，记住上次站点。

**显示/隐藏**：主窗口含"AI"页（`WebEngineView`）；自动化期间按 `browser_hidden_during_run` 隐藏，随时可点"显示浏览器"人工接管；隐藏只是不显示，页面仍活着，会话不中断。

**站点适配器写在 params.json（不硬编码，用户可自改）**

```json
{"id":"deepseek","name":"DeepSeek","url":"https://chat.deepseek.com/",
 "input":["textarea#chat-input","div[contenteditable='true']"],
 "send":["div[role='button'][aria-disabled='false']","button[type='submit']"],
 "assistant":".ds-markdown",
 "stop":["div[class*='stop']","button[aria-label*='停止']"]}
```

**页面稳定判定（替代固定延时）**

1. 发送前：输入框可见、未 disabled、内容为空
2. 发送后每 300ms 轮询 JS；"生成中" = 命中 `stop` 选择器 或 最后一条助手消息长度在增长
3. **稳定** = 连续 2 次轮询（≥600ms）同时满足：无 stop 元素、innerText 长度不变、发送按钮回到可用
4. 最短等待 800ms（防首包未到就误判完成）
5. 硬上限 `ai_wait_ms`（默认降到 20s），超时按"部分结果"交给提取规则
6. 目标：平均等待 3–6s（现在是固定 15s）

**发送**：纯 JS 注入，不碰剪贴板不碰鼠标。`contenteditable` 用 `document.execCommand('insertText')`（自带 input 事件）；`textarea` 用原生 setter + `dispatchEvent(new Event('input',{bubbles:true}))`；再 click 发送键，找不到则合成 Enter 键事件。

**读取**：取 `assistant` 选择器**最后一个**节点的 `innerText`，剥离代码块与「复制/点赞」按钮文字。

**选项提取规则 `core/answer/extract.py`（纯函数，核心）**

预处理：全角→半角、去零宽字符、去 markdown 装饰（`**` `` ` `` `#`）、统一大写；候选集 `V` = 本题实际选项字母。

| 层 | 规则 | 例 |
|---|---|---|
| L1 显式答案 | `(最终答案\|正确答案\|答案\|应选\|故选\|选择)\s*[:：]?\s*([A-F](?:\s*[、,，和/]?\s*[A-F])*)`，取**最后一个**匹配 | `正确答案：B` |
| L2 独立字母行 | 去标点后整行 `^[A-F]{1,6}$` 或 `^[A-F](\s*[、,，]\s*[A-F])+$`，取最后一行 | `B` / `A, C` |
| L3 加粗标题 | `**B**`、`### 答案：B` | |
| L4 行内提及 | `选项\s*B`、`选\s*B`、`B\.`（且 B ∈ V） | |

后处理：过滤到 `V` 内（空即失败）；单选取首个；多选全留去重排序；判断题把 `正确/对/√/True/是` 映射到文本含该词的选项，字母规则仅兜底。

失败链（**绝不随机点选，宁可不答也不污染统计**）：① 更严提示词重发（"只输出选项字母，不要解释"）最多 2 次 → ② `difflib.SequenceMatcher` 全文对选项相似度，取最高且 > 0.35 → ③ 记录"AI 未给出可用答案"并跳过。

语料回归：真实回复存 `logs/ai_replies/`，`tests/test_extract.py` 通过率要求 ≥ 95%。

验收：Kimi 与 DeepSeek 各登录一次重启不丢；连问 5 题提取 5/5；平均等待 < 8s；隐藏模式无人值守 5 题；显示模式人工接管不打架。

**分期落地**：S6b-1（`v4-s6b-browser-shell`，2026-11-27）已完成“外壳 + 登录态 + JS 通道”——
`BrowserPage.qml`（281 行）+ `Main.qml` 常驻 `browserLoader`（切页不销毁，`evalTag` 记号验证）+
WebEngine 在 `QGuiApplication` 之前初始化（import 156.8ms / initialize 0.0ms）+ profile 落
`%LOCALAPPDATA%\CleanHelper\webprofile`（端到端生成 34 文件含 Cookies）；**600 tests OK**；
真实入口 QML 载入 1.23s，点开 AI 页到 Kimi 首页渲染完 4.5s。

**S6b-2 落地**（`v4-s6b2-answer-wiring`，2026-11-27）：把浏览器接到 `Session` 上。

- `params.ai_mode` ∈ {`browser`（默认）, `window`}：browser 模式不要求标定、不截图、不走 OCR，
  `_build_session()` 把 answerer 换成 `BrowserAnswerSource`；window 模式仍是原来的外部窗口那套。
  另一条受管键 `browser_hidden_during_run` 控制运行期是否把浏览器画面藏起来（`setHidden`，
  页面与登录态不动），`_on_finished` 先还浏览器再复位 `running`。
- 设置页加「AI 答案来源」卡（两颗按钮二选一 + 隐藏开关，选 window 时灰掉）；答题页按模式切换
  副标题 / 状态胶囊 / 卡片（browser 显示站点与「打开 AI 网页」，window 显示标定四项）。
- 真机上摸出三条 S6a 离线测试看不到的结论，都已写进代码：
  1. **发送键的可用性不能当“这一轮结束了”**：空输入框时 Kimi 是
     `class="send-button-container disabled"`、DeepSeek 是 `aria-disabled=true`，拿它要求稳定
     的结果是每题白等到上限（45s）。`_FreshProbe` 因此把 `send_enabled` 一律按 True 看，
     稳定只靠“无停止键 + 文本不再变”（`wait.py` 语义不变，S6a 测试不受影响）。
  2. **`send_ok` 会谎报**：未登录时 `btn.click()` 只弹出登录面板，输入框里的字原封不动，
     回值却仍是 `clicked`。`BrowserModel.send_text` 点完之后再读一次输入框（`pagejs.input_text_js`），
     字还在就改报 `no-send`，`BrowserAnswerSource` 据此跳过本题并提示去登录——单题 1.4s
     收敛，不再白等一个上限（修前 5 题各 48.3s）。
  3. **流式首包是占位词**：文心一言先吐“信息整理中”，网络等待期文本停滞 0.6s，
     “连续两次轮询不变”会把占位词当答案。`_FreshProbe` 加 `SETTLE_S=0.9` 静默窗，并把
     “比 12 字短、且一个选项字母都没有”的文本按占位词处理。
- 8 个默认站点的登录态盘点（`_build/s6b2_sites.py`）：Kimi / DeepSeek / 豆包 / 通义千问 /
  智谱清言 / 腾讯元宝**未登录**，文心一言**已登录**，ChatGPT 载入失败（网络不通）。
  未登录站点的正确行为已验：每题 1.4s 判失败并提示登录，不吞题、不白等。
- 验收：**646 tests OK**（600+46）；真机**文心一言连问 5 题 5/5**（A / B / C / D / ABD，
  3.2~5.5s，含多选）；`start()` → `hidden=True` → `stop()` → `hidden=False` 通过；
  `_build/s6b2_smoke.py` 支持 `--site` 与 `--login-wait`，登录后可一键重跑。

**S6b-4 落地**（`v4-code-block-copy`，2026-11-27）：题干带代码块的题，豆包会说“题目不完整”。

- 题库 App 的代码块不换行，`SELECT * FROM employees WHERE salary > 10000;` 在屏上只剩
  `SELECT  FROM I employees salary WHERE`（右缘裁断 + OCR 错字），这么发过去必然答不了。
- 代码块右上角是语言标签 + **「复制」按钮**，点一下就把原文写进手机剪贴板，scrcpy 5.0.1
  默认把设备剪贴板同步到电脑（实测 0.11s）。新增 `core/codeblock.py`：`find_copy_buttons`
  （整行白名单 `复制/拷贝/copy/复制代码` + 中心 x ≥ 0.55 屏宽，题干里的“点击复制按钮”
  不会误命中）、`compose`（题干 + `CODE_NOTE` + 原文，并清掉 `EDGE_CUT_TIP/NOTE`）、
  读写剪贴板（`pyperclip`）。
- `Session._grab_code_blocks`：点之前先把电脑剪贴板写成哨兵 `SENTINEL`——设备复制的内容
  可能跟上一次一模一样，不置哨兵就分不清“点了没反应”和“复制成功但内容相同”；点后轮询
  15×0.1s 取非哨兵内容，写哨兵失败则退回“比对旧内容”。长题（`long_mode`）不取。
- 同一道题还牵出两处选项丢字，一并修：`WATERMARK_RE` 里的 `\b\d{5,}\b` 会把含
  11000/10500/12000/10000 的选项正文整行当水印丢掉（改成只有整行纯长数字串才算水印）；
  `_append_text` 的“短片段已出现在正文里就跳过”会把 A 的折行尾数 `00` 吃掉
  （`...9500,120` + `00` → `...12000`，改成只认首尾重复 + 接缝两边都是数字时不空格）。
- 归属规则收成一份 `_attribute_rows`：真机上生效的是“前缀拟合”路径，而只改“竖带槽位”
  路径时结果一点没变——两处各写一遍就会差半拍。
- 验收：**686 tests OK**（663+23）；金标 paddle 8/8、相似度 1.000；真机截图 → OCR → 解析
  → 点复制 → compose，A/B/C/D 四段文本完整、取回 `SELECT * FROM employees WHERE salary > 10000;`；
  拼好的题面真的发给豆包，**答 B**（期望 B，1.5s 判稳定）。

**S6b-3 落地**（`v4-doubao-send-fix`，2026-11-27）：换到豆包后“发得出题、读得到回复、停得下来”。

- 豆包的发送键命中外层包装、且灌字与点击挤在同一帧里（React 还没重渲染），点了等于没点。
  `pagejs` 拆成 `fill_js`（只灌字）+ `press_js`（等一拍再点），`BrowserModel.send_text`
  改四步循环（等输入框 → 空一拍 → 等发送键 → 复核后重来，`SEND_ROUNDS=3`）；
  `send_js` 降为探针兜底，`__inner`/`__fire` 提供合成指针的替代路径。
- 发不出去时不再“每题重试到失败上限”而卡住：`AutomationModel._fatal_stop()` 直接置停止位。
- 回复选择器改为 `[class*='receive'] > div > div:first-child`（修前命中的是含
  `--conversation-message-content-padding-right` 的空布局节点，永远读不到正文）。
- 验收：**663 tests OK**（646+17）；真机豆包连问 **5/5**（9.7 / 5.0 / 4.9 / 4.5 / 5.2s）；
  叫停 → 返回 **0.1s**。

**S6b-5 收口**（`v4-s6b5-batch-regress`，2026-11-27）：browser 模式**整组真机回归**。

- 验收工具 `_build/batch_regress.py` 走产品路径（QML → 设备页连接 → `build_session` →
  `Session.run()`），段 A 连跑 N 题、段 B 启动 5s 后叫停；`TapDevice` 记录每次点击
  （时间/名字/坐标/成败），报告汇总状态迁移、每题判分与导出目录。题目随机，所以验的是
  **模块接缝**（题面解析 → 发题 → 盯页 → 点选项 → 判分 → 翻页 → 组末 → 统计 → 导出），
  不依赖抽到代码块题。
- 第一轮 6/6、导出 md/xlsx 与统计一致、叫停 2.0s；但导出的 **md 反向暴露两处折行归属缺陷**
  （第 2 题 C 的 `gs;` 被塞到 D 前面、第 3 题 D 的 `department` 被丢掉）。根因是“最近锚点 +
  `row_gap*0.6` 半径”：折到第 4 行时它离下一项更近、或超出半径。`_attribute_rows` 改为
  **区间归属**（最后一个 `anchor_y ≤ y + 0.25*row_gap` 的锚点，末项另用一整倍行距挡页脚），
  加 2 条 TDD 测试并用真机截图做确定性回放（`_build/replay_opts.py`）验证。
- 第二轮跑到第 4 题卡住：**相邻两题答案都是 A**，豆包 1 秒就回了 `答案：A`，但新回复文本与
  页面上挂着的上一题一字不差，`_FreshProbe` 的 `stale = 文本与基线相同` 永不解除 → 三次
  “没等到新回复” → `fatal` 停机（诊断脚本 `_build/doubao_diag.py` 证明豆包侧完全正常）。
  修法是把“有没有新回复”从“文本是否不同”改成“**助手消息条数是否增加**”：
  `probe_js` 返回加 `count:nodes.length` → `parse_probe` 解析 → `wait.Probe` 加 `count` 字段 →
  `_FreshProbe.stale` 要求“文本相同**且**条数没增”，条数增了也算 `changed`；`_ensure_idle`
  顺手把发送前的最后一帧交出来当基线（不多打一次探针）；不返回 `count` 的站点自动退回旧行为。
- 验收：**692 tests OK**（688+4）；金标 rapid **8/8**、相似度 1.000；真机第三轮 **6/6**、
  答错 0、叫停 **0.2s**，序列 A / A / D / A / B / A（含相邻同答案），两次命中代码块「复制」
  按钮，导出 6 题 / xlsx 7 行 × 6 列，状态迁移 13 次含 `group_end` 与「再来一组」。

**S6b-6 体验修补**（`v4-s6b6-console-preview`，2026-11-27）：日志与终端同口径、预览不再悄悄停摆、点连接不再多出 scrcpy 窗口。

- 用户报三件事：终端中文乱码、软件内日志“过于精简”、终端被 WebEngine 的
  `js: …was preloaded using link preload…` 刷屏；同一时段还看到“预览空白 / 窗口未响应 /
  点连接后又多一个 scrcpy 窗口”。后者定位为**取证脚本残留**：诊断用的
  `scrcpy --turn-screen-off` 在后台把手机显示关掉并持续截屏，用户启动软件后误以为“自动连接”，
  再点连接就多起了一个 scrcpy；**旧判断**说“关屏后 `adb screencap` 只能拿到关屏前那一帧，预览
  看起来就是空白”——**这句在 S6b-6b 被真机推翻**（见下）。
  进程与屏幕已恢复（`keyevent 224`），但**“关闭手机屏幕”与预览的冲突是真实缺陷**。
- 用户紧接着又报“窗口未响应 / 打开就自动连接 / 点连接再加一个 scrcpy 窗口”，逐条查实
  （`_build/gui_latency_diag.py`）：GUI 线程挂 20ms 心跳跑 20s，**平均 20.0ms、p95 32ms、
  最大 63ms、超过 300ms 的 0 次**——外壳本身不卡；只打开软件（不点连接）时 `scrcpy.exe`
  计数 **0 → 0**，预览只读截屏、从不自己起镜像，所谓“自动连接”是预览自动出画面的错觉；
  真凶是上一次运行没退掉、还挂在桌面上的 scrcpy 窗口。
- 日志：新增 `ui/console.py`——`prepare_console()` 把 Windows 控制台切到 65001 并统一两个流的
  UTF-8 编码（乱码根因是 UTF-8 字节被按 GBK 读）；`install(Logs)` 用 `Tee` 把每一行镜像到日志页
  （以前日志页只收各模型 `_note()` 的几句，所以“过于精简”），并按标志串丢掉 preload 噪音；
  Chromium 的 `js:` 走**原生 fd 2**，只换 `sys.stderr` 拦不住，所以再把 fd 2 接到管道上按行过滤
  （S6b-6 真机确认：只换 `sys.stderr` 时 `js:` 照旧刷屏）。
- 预览：`PreviewSource` 不再“连续失败到上限就退线程”。真机两次踩到——启动那一刻设备还没枚举
  出来、刷题时 adb 被 Session 占满——线程一退就没人叫醒，预览从此停在旧画面且日志里看不见
  （状态只 `print` 到终端）。现在没设备/截图失败都**退避重试**（2s 一轮，同一条状态只报一次），
  只有 `stop()` 收线程；设备后插上也能自己开始出帧，不用先点一次“连接”。
- 勾了「关闭手机屏幕」时，连接日志说明手机屏会熄、预览照常实时（此句在 S6b-6b 改正，
  详见下一段）。
- 跨进程去重：`launch_scrcpy` 原来只在**同一个** `AdbService` 实例内防重（`_scrcpy_proc` 还活着
  就跳过），重启软件后那份引用是空的，于是每点一次连接就多一个窗口。判据换成设备端
  `/proc/net/unix` 里的 `@scrcpy_<scid>`：真机实测 3 个窗口 ↔ 3 个 scid，新起一个变 4、收掉
  回 3，不残留；比数 `scrcpy.exe` 准（数不出来是哪台设备），也比 `ps` 可靠（NAME 列截到
  15 字符，`com.genymobile.` 压根不含 “scrcpy”）。已有会话就**跳过启动**并说明怎么接管，
  不擅自杀用户的窗口；查询失败一律当没有——宁可多开一个，也不卡住连接。
- fd 2 管道防阻塞：`_pump_native` 写回控制台失败时原来直接 `return`，读端一没、64KB 满之后
  任何写 fd 2 的线程（包括 GUI 线程里打的 Qt 告警）都会永久阻塞——pythonw 启动必然走到这条
  路，表现正是“窗口未响应”。现在写不出去只丢那一行，日志页照旧收；半行缓存也加了 64KB 上限。
- 验收：**711 tests OK**（692+19：`tests/test_console.py` 11 条、`tests/test_scrcpy_dedupe.py`
  7 条、预览自愈 1 条）；真机 `_build/log_regression.py`——日志页出现
  `[qt] 预览已连接 PCT_AL10 46HU…`（以前只有终端有），两条噪音路径（`print` 与
  `os.write(2)`）在终端与日志页**都是 0 行**，而 CSP 一类真告警照旧保留；
  `_build/scrcpy_skip_check.py`——“上一次留下的会话”在设备端就绪后，干净实例调
  `launch_scrcpy` 返回“跳过启动：…已有 1 个”，`scrcpy.exe` **1 → 1**。

上面那行验收里的
“登录重启不丢 / 连问 5 题 / 平均等待 / 隐藏模式无人值守 / 人工接管”需要接线后才有场景，
文字上由本拍覆盖；**“重启后登录不丢”仍待用户在已登录站点上重启一次确认**。

**S6b-6b 结论更正**（`v4-s6b6-screenoff-note`，2026-11-27）：**“关屏会冻结预览”是错的**。

- 用户现场反馈：勾着「关闭手机屏幕」也能正常预览，屏幕开关也正常。这句把 S6b-6 的
  结论顶了——当时用的是 `input keyevent 223` 做实验，测出帧全黑且冻结（亮度 0.0、三帧 sha
  相同），就当成 scrcpy 的行为写进了代码注释、日志文案与文档。
- 真机重做（`_build/scrcpy_screenoff_live.py`）：用**产品同款参数**起真 scrcpy
  （`--stay-awake --turn-screen-off --max-fps 60 --video-bit-rate 16M`），设备状态是
  `mWakefulness=Awake / mStayOn=true / Display Power: state=ON`，三帧 sha
  （`a83661…` / `6f6104…` / `b945bb…`）**全不同**、亮度 146.9 → 246.6 → 246.6——
  **预览是实时的**。
- 差别在“关什么”：`keyevent 223` 把设备打进 `Asleep`（合成器停，screencap 只能给黑帧），
  而 scrcpy 只关**显示输出**、`--stay-awake` 维持系统 interactive，`screencap` 照常出帧。
  两个动作肉眼都是“手机屏黑”，但 screencap 的结果完全不同。
- 改正：`ui/device_model.py` 的连接日志改成“手机屏会熄灭，右侧预览不受影响（仍按实时
  画面刷新）”，注释里写明旧结论为何错；新增 `test_screen_off_note_says_preview_still_
  works` 盯住这句承诺（不断言“停在关屏前”）。**代码行为没变**，改的是说错话的地方。
- 验收：**712 tests OK**（711+1）；真机两轮对照——`keyevent 223` 关屏 `sha` 全同（亮度 0.0），
  scrcpy 关屏 `sha` 全不同（亮度 246.6），证明判据本身是分得开的。

### S7 超能模式（功能 5）

```json
"supermode": {"enabled": false, "app_name": "数智江南", "package": "",
  "steps": [{"find":"学习强行"},{"find":"信息技术部"},{"find":"我的任务"}],
  "data_source": "ocr", "expand_depth": 2, "max_refresh": 3}
```

- **启动 App**：优先 `am start -n`；包名未知时 `monkey -p <pkg> -c android.intent.category.LAUNCHER 1`；反向读包名用 `dumpsys window` 解析 `mCurrentFocus`
- **词语点击链**：每步 截图 → OCR → 定位文本中心 → tap → **等页面稳定**（连续 2 次截图 dHash 距离 < 阈值，间隔 400ms，上限 6s）→ 下一步；找不到就上/下滚最多 2 屏，仍失败中止并报"第 N 步未找到「xxx」"
- **仪表盘读数**：滚动 + 截图 + OCR，同一 y 带文字聚成行，正则 `(\d+)\s*/\s*(\d+)` 提进度，`done < total` 即未完成；同 y 带右侧的「前往答题」记坐标；支持两级下钻（总览 → 研发陪练 → LINUX/PYTHON/…）；同名取最内层
- **作答**：点「前往答题」→ 等稳定 → 走标准答题流程（`cdp` 通道单题 <100ms；`ocr` 走经典链路）
- **刷新**：取题失败/无题 → 左上角 `<` → 弹窗点「退出」→ 重走最后一步，最多 `max_refresh` 次
- **CDP 生产化**：`tools/cdp_probe.Session` → `core/cdp.py`，补 `close()` 与 `adb forward --remove` 清理（防 9222 泄漏），异常自动回退 OCR
- 启用时提示：**「超能模式仅支持选择题，不支持简答题」**
- 验收：真机从桌面走完整链路，识别 6 个刷题项并挑对未完成项；人为断题触发刷新成功；两条通道都能跑

**S7.1 纯函数层**（`v4-s7-supermode-rules`，2026-11-30）：`core/supermode.py`，只做“看屏 →
结论”，不碰 adb / Session / 日志。

- `normalize` / `fold`：NFKC 把全角空格、全角斜杠、全角括号折成半角，`normalize` 再去空白
  并小写——“我的 任务（3）”与“我的任务(3)”是同一个串；`fold` 保留空白，给进度正则用。
- `find_text`：**完全相等 > 前缀 > 包含**，同级取最靠上再靠左。这条优先级是实机逼出来的：
  仪表盘上「我的任务」与「我的任务(3)」并存时，只有前者是标题栏，命中到后者就下钻错层。
- `dashboard_rows` / `Row` / `pick_pending`：按中心点 y 邻近聚行（`SAME_ROW_Y`，可调）、
  行内按 x 排序拼文本、`(\d+)\s*[/／⁄]\s*(\d+)` 提进度（OCR 会把半角斜杠读成全角）、
  行内最靠右的「前往答题 / 去答题 / 继续答题 / 开始答题」记作动作按钮。
- `dhash` / `distance` / `is_stable`：8×8 灰度块均值比大小，64 位；阈值 **6/64**。
- 真机验收（`_build/supermode_live_check.py`，当前页是答题页 1080×2310、13 行 OCR）：
  - `find_text` 拿每条原文找自己，**10/10 命中且坐标误差 0px**；加空格与全角空格写法也都命中；
  - `dhash` 同屏两帧距离 **0**，两张不同题的截图距离 **12**（阈值 6 正好卡在中间），
    单帧耗时 **33ms**（6s 上限内最多 15 次，可接受）；
  - 合成三行仪表盘（3/10、10/10、无进度）→ 聚成 3 行、挑中「研发陪练 3/10」。
- **真机逮到一个真问题**：答题页顶部的题号「1单选题 1/5」也会被聚成一行并读出进度 1/5，
  `pick_pending` 原来把它当成了“没做完的任务”。改成默认**要求该行带动作按钮**——仪表盘
  每行都有「前往答题」，没有按钮的行本来也点不动；`require_action=False` 保留宽松口径给
  调试用。改完真机复测：答题页“挑中的行：无”，合成仪表盘仍挑中 3/10 那行。
- 验收：**735 tests OK**（712+23：`tests/test_supermode.py`）。

**S7.2 执行链**（`v4-s7-supermode-spine`，2026-11-30）：`core/spine.py`，把“看屏 → 结论”
接上手——“那就点一下，等它稳住，再看下一屏”。与 `Session` 不互相 import：答题仍归 Session，
Spine 只把人送到答题页。

- `current_package` / `current_activity`：从 `dumpsys window` 的 `mCurrentFocus` 反查，
  实机取到 `com.jnbank.jnsg/com.jnbank.jnsg.activity.page.LoadZipActivity`。
- `launch_app`：有 Activity 名走 `am start -n pkg/activity`，**只有包名时走
  `monkey -p pkg -c android.intent.category.LAUNCHER 1`**——monkey 不需要 Activity 名，
  比猜一个更稳；实机 monkey 0.43s 回首页。
- `wait_stable`：连拍两帧比 dHash，稳定即返回。**但它只看画面动没动**——实机上点进
  「学习强行」后三帧距离全 0、整屏却只有 5 行、正中写着“加载中...”，因为加载画面是静止的。
- `wait_page`：稳定之后再问一句 `looks_loading`（`core.supermode.LOADING_WORDS` 命中即
  “还没就绪”），没就绪再等一轮，总上限 15s。改成它之后同一页从 5 行等到 **38 行 / 4.59s**。
- `tap_text` / `walk`：找词 → 点中心 → 等稳定；找不到就**下滚 2 屏**再找，还没找到就
  **滚回原处**（页面停在半截会让下一步的“取最上命中”越跑越偏）。
- `go_home`：按返回直到看见首页特征词（`HOME_WORDS = 存贷款实况 / 待办事项`），**每按一次
  都重新判断**；前台包名换掉（退出 App）立刻停。
- 真机验收（同一台 1080×2310）：
  - 首页 39~40 行；`launch_app` + `wait_page` **5.81s**；
  - `walk(["学习强行"])` **8.09s**，点 (413,1347)；
  - `walk(["学习强行", "信息技术部"])` **14.95s**，第二步点 (144,815)，落进部门页
    「信息技术部(6)」+ 右侧智能体列（我的任务 / 重点业务陪练 / 风险传导陪练 / 科技法规陪练 /
    研发陪练 / 信息技术部杨老师…）；
  - **滑动有效**：滚一屏后 dHash 距离 **20**（阈值 6）。上一段曾因“38 行 → 38 行”误判
    “滚不动”，实际是行数巧合，这一条纠正回来了；
  - **真机逮到越界**：从部门页连按 3 次返回**直接退到桌面**（`com.huawei.android.launcher`）。
    加 `go_home` 逐次判断后复测：只按 **1 次**就停在 App 首页，前台仍是 `com.jnbank.jnsg`。
- 验收：**761 tests OK**（735+26：`tests/test_spine.py` 23 条 + `test_supermode.py` 3 条）。
- 仍挂账：① OCR 仍是每屏 3~4s，`walk` 三步约 22s，只有 S7.4 的 CDP 能砍到毫秒级；
  ② 页面标题会跟步骤词撞（`find_text("学习")` 命中页头“学习强行”），步骤词要写全；
  ③ 「前往答题」与进度行还没在真机上见到，要等 S7.3 点进「我的任务」那一层。

**S7.3 仪表盘下钻与交接**（`v4-s7-supermode-dashboard`，2026-11-30）：新增
`core/dashboard.py`（`Dashboard.open/read/pick/enter/choose`），把“走到页”与
“看这一页”接起来。答题仍归 Session，本模块不点选项。

- **链路是三步，不是两步**（用户纠正）：首页 → 学习强行 → **信息技术部** → 我的任务。
  部门页右侧那条「我的任务」是“最近使用”带出来的，跟部门过滤无关；必须先点部门。
  `TASK_STEPS` 就按序写死，省掉一步会进到错的列表。
- **启动不等于回首页**：`monkey` 只把 App 调到前台，不重置页面。S7.3 取证时手机停在
  「我的任务」页，`launch_app` + `wait_page` 拿到 39 行（凑巧也是 39 行），第 1 步
  「学习强行」直接找不到、白滚 5 次 31.57s。新增 `Spine.open_app()`：启动后统一走
  `go_home`。
- **这一页不是 `3/10` 进度**，而是一张卡三行：`风险传导 前往答题>` / `任务目标 已练习
  超目标 完成率` / `20 22 (空) 110.00%`。`core.supermode` 新增 `Card` + `cards()`：
  带按钮的行起头、表头词命中两列以上认表头、数值按 x 归到最近的列。
  `METRIC_ROW_GAP=300` 是护栏——实机屏底「研发陪练」只露出数值行，332 差点被算进
  「科技法规」（表头也被跟着覆盖，所以护栏在**表头行**上也要生效）。
- **挑卡规则**：`pick_lightest` 按已练习升序、跳过简答题（`DEFAULT_SKIP_WORDS =
  ("风险传导",)`，实机它是简答题、进去没有选项），无已练习的排最后。
- **交接判据**：`quiz_page()` 认题型（单选题/多选题/判断题/不定项选择题/填空题）+
  最靠上的题号，`Dashboard.enter` 点完就报“已进入答题页：单选题 1/5”；认不出就
  记“这一屏不像答题页”，不把控制权交出去。
- 真机验收（1080×2310）：
  - `open` **42.32s**（含「信息技术部」页 `wait_page` 真的等了 3 轮），三步点击
    (413,1347) / (144,816) / (582,559)，落在 39 行的「我的任务」页；
  - `read` 三张卡全对：风险传导 20/22/110%、重点业务 50/65/130%、科技法规
    50/84/168%；`pick` 挑中**重点业务**（65 最少，风险传导被跳过）；
  - `enter` **4.44s** → 「|单选题」「1/5」+ 题干 + A/B/C/D + 「查看提示」，日志
    `已进入答题页：单选题 1/5`；三次进入是三道不同的题（每轮练习重新抽题）；
  - `go_home` 从答题页按 **3 次**返回、18.37s，回到首页且前台仍是 App。
- 验收：**800 tests OK**（761+39：`tests/test_dashboard.py` 24 条 + `CardsTest` 11 条
  + `QuizPageTest` 4 条）。
- 仍挂账：① 「前往答题」点进去的落点只有 13/15/12 行三种 OCR 形态，选项字母有时
  单独成行（`B.` 与 `B:每两年` 分两行），交给 Session 前要按 `quiz_parser` 的口径
  再核一次；② 每条链路 ~50s，S7.5 的 UI 上要给出“正在找第几步”的进度反馈；
  ③ 「任务总览 4/4 已达标」那一小块还没用上，将来可作“全部完成就别再跑”的短路判据。

**S7.4 CDP 生产化**（`v4-s7-supermode-cdp`，2026-11-30）：`tools/cdp_probe.py` 的
`Session` 搬成 `core/cdp.py`（460 行），答题页从“截图 + OCR 1.3s”变成“读 DOM 8ms”。

- **为什么要搬**：探针是诊断脚本——端口写死 9222、不留清理、出错直接 `SystemExit`。
  `adb forward tcp:<port>` 是**宿主机全局**端口，固定一个值迟早会撞（9222 是 Chrome
  调试的常用口），进程崩了还会留下指向死 socket 的映射。现在端口按 `9300 + pid % 200`
  现算（实机 pid 12039 → `tcp:9339`），每次连之前重新读 `/proc/net/unix` 发现 socket，
  App 重启换了 pid 也能接上。
- **`@` 前缀是个坑**：`/proc/net/unix` 里的名字是 `@webview_devtools_remote_12039`，
  而 `adb forward localabstract:` 要的是**裸名**——带上 `@` 会映射到 `\0@webview…`
  这个不存在的地址。探针当年是隐式切掉的，这次写进注释与单测，免得以后“顺手留着”。
- **`close()` 必须真清**：关 WebSocket + `adb forward --remove tcp:<port>`；可重复调用，
  第二次一条命令都不发。`open()` 里选页失败也自己 `close()`——所以回退演练跑完，
  `adb forward --list` 是空的，不会留下孤儿映射。
- **失败自愈一次**：WebSocket 断掉多半是 App 重启（pid 与 socket 名都变），读失败时先
  `close()` 再重新 discover 重读一遍，两遍都失败才抛 `CdpError`。
- **回退不靠自觉**：`read_quiz(cdp, spine)` 统一三条出口——`("cdp", dict)` 读到了、
  `("ocr", lines)` 通道不可用已回退、`("none", None)` 两条都没有。**CDP 答上来但
  `ok=false`（这一页不是答题页，比如停在仪表盘）不算故障**，不拿 OCR 去重试。
- **DOM 里两处脏数据，生产化时才露头**：题干是 `[题目：]借款人贷款…`（方括号是页面
  自己的标记）、选项 `raw` 是 `A.A:正确`（「A.」与「A:正确」两层 span 各带一次字母，
  探针只剥一层）。`normalize_quiz()` 擦掉这两处，`raw` 与 `px` 原样保留。选项前缀正则
  **要求标点**，否则 `f(x) 的定义域` 会被当成选项字母剥成 `(x) 的定义域`。
- 真机验收（1080×2310）：
  - `open` **0.27s**：`socket=webview_devtools_remote_12039`、`pid=12039`、`tcp=9339`，
    页 url 是 `file:///data/user/0/com.jnbank.jnsg/files/microApp/…/szjnXxqh/index.html
    #/home/dailyExercises`；
  - `quiz()` 第一次 **66ms**（含建链）、第二次 **8ms**（纯读取），两次题干完全一致；
    判断题那轮读到题干 + `A 正确 / B 错误`（px 540,755 / 540,918），单选题那轮读到
    4 个选项 `3年/5年/7年/10年`；
  - **同屏 OCR 对照**：14 行里 `A．：A:3年`、`B.`（字母单独一行）、`D.D:10年` —— 字母
    与内容分裂、重复，正是 CDP 要解决的问题；CDP 一次拿到 12 个文本叶子、4 个选项坐标；
  - `close()` 后 `adb forward --list` **为空**，再 `close()` 新增日志 0 行；
  - 回退演练（`want="这个页面不存在"`）：抛 `CdpError` → `read_quiz` 回 `("ocr", 15 行)`，
    耗时 3.67s，演练后 `forward --list` 仍为空。
- 验收：**842 tests OK**（800+42，`tests/test_cdp.py`：连接/清理/重连 29 条 +
  `NormalizeQuizTest` 8 条 + `ReadQuizTest` 5 条）。
- 仍挂账：① CDP 只覆盖 WebView 页，首页与部门页仍是 OCR——`open` 41.61s 全花在那三步上，
  答题页只占 0.27s；② 判分页（`.card` 之外的「答案解析」区）还没读，等 S7.6 接入答案
  校验时补；③ `nodes()` 只按几何框过滤，`display:none` 的节点会不会混进来还没验过。

**S7.5 UI（超能模式卡）**（`v4-s7-supermode-ui`，2026-11-30）：`params.supermode` 段落地，
答题页多一张「超能模式」卡。**这一拍只做“配得上”，不做“跑得通”**——编排接进 `Session`
归 S7.6，现在 `start()` 只多打一行 `>>> 超能模式…`。

- **段只有 5 个受管键**：`enabled / app_name / package / steps / data_source`；计划里的
  `expand_depth` / `max_refresh` 由 `normalize_config` **原样带过**——和 `ParamsModel` 对单个
  坏值的 `_invalid` 口径一致，手写的键不许被界面抹掉。
- **空链不合法**：`steps` 三种写法都收（`[{"find":…}]` / `["…"]` / 一整行字），但空词表
  一律回默认三步。第一版 `_step_entries` 的字符串分支直接返回，`steps: ""` 会产出空链，
  被 `test_empty_step_chain_falls_back_to_default` 逮到；修后覆盖 `[]` / `""` / `"   "` /
  `[{"find": ""}]` / `["  "]` 五种写法。
- **一行字承载整条链**：`split_steps` 认 `→ / -> / > / | / 、 / ; / , / 换行`（NFKC 折叠后），
  空段丢弃、**不去重**（返回再点同一个词是合理的）、截 `MAX_STEPS=8`；`steps_to_text`
  反向拼回 `A → B → C` 给界面。
- **模型层**：`ParamsModel` 加 `SUPERMODE_KEY`、一个 `supermodeChanged`（段内任一字段变化
  只发这一个，QML 只挂一个信号）和 6 个属性（`supermodeEnabled / StepsText / Steps /
  StepCount / UseCdp / Source`）。`updates()` 整段写回；段被写成非对象
  （`"supermode": "oops"`）时记 `_invalid`、落盘跳过该键。
- **Automation 属性**：`supermodeEnabled` / `supermodeText`（`已启用：3 步 · CDP` 或
  `超能模式未启用`）/ `supermodeHint`（恒定带“仅支持选择题”，启用后追加进入顺序）。
  `Params.supermodeChanged` 直接转发到这里，页面不读 `_supermode` 私有字段。
- **卡片**（`objectName=quizSupermodeCard`）：启用开关、步骤链 `TextField` +「恢复默认」、
  CDP 开关、提示文案（未启用橙色、启用灰色）。控件用 `pullSupermode()` 单向回填，
  步骤链**只在没有焦点时回填**——每键归一化都会改写文本（吃掉尾部分隔符），无条件回填
  会把光标顶回去。
- **步骤链为什么是 `TextField`**：`test_quiz_prompt_two_way` 断言答题页只有一个 `TextArea`
  （prompt）。换控件比改断言便宜，也把“一行字”的口径写进了控件本身。
- **未启用不禁用控件**：第一版 `enabled: Params.supermodeEnabled && !running`，但显式
  `color: Theme.text` 让禁用态看不出灰——看着能填、点了没反应。改成与启用解耦
  （只有运行中禁用）：先填链再启用本来就是常见顺序。
- 验收：**869 tests OK**（842+27：`test_supermode` 15 条归一化/切分、`test_qt_models` 6 条
  段读写与“不抹手改键”、`test_qt_pages` 2 条卡片双向、`test_automation` 4 条文案与信号转发）；
  GUI 实拍三张（`_build/quiz_supermode_{off,on,on_ink}.png`，1180×800，QML 警告 **0**）：
  未启用 `超能模式未启用` + 橙色提示、启用后 `已启用：3 步 · CDP` + 灰色带链提示、
  深墨蓝下同卡可读；输入 `首页/学习强行、我的任务/返回` 回填成
  `首页 → 学习强行 → 我的任务 → 返回`。
- 仍挂账：① 编排还没接进 `Session`（S7.6）——现在启用只影响日志与提示；② `app_name` /
  `package` 没有界面入口，等真正启动 App 那条接线时一起给；③ 超过 8 步是**静默截断**，
  卡片只说“最多 8 步”，看不出被砍了哪几步。

**S7.6 编排接进 `Session`**（`v4-s7-supermode-flow`，2026-12-01）：新增 `core/flow.py`
（`SupermodeFlow`），`Session` 从此**真的会自己走进答题页**——S7.5 的“启用只影响日志”到此兑现。

- **分工**：`Spine` 管“怎么走到某页”、`core.supermode` 管“这一页上有什么”、`Dashboard` 管
  “读卡 / 挑卡 / 点进”，本模块只管“按运行期节奏串起来”。交给 `Session` 的只有三个动作：
  `open()`（从桌面进答题页）、`next_quiz()`（组结束换卡）、`refresh()`（断题重进）。`Session`
  不认识 `Spine` / `Dashboard` / `Card`，只认这三个动作和一屏 `(frame, lines)`——答题（解析、
  点选项、判分）仍归 `Session`。
- **两条预算分开记**：`max_refresh`（配置段手写，默认 3，`0` / 负数 / 非数字一律回默认）管
  “重进”；`MAX_CARDS=12` 管“整轮最多进几张卡”。后者防的不是重进，是在一张永远「已练习 0 次」、
  点进去没题的坏卡上绕圈。
- **先看再按**（`_leave_quiz`）：先用 `sm.cards(lines)` 判断是不是已经在仪表盘，不是才按
  `input keyevent 4`；这一按若弹出「退出」确认框，点的是「退出」而不是「取消」，随后
  `wait_stable` + `wait_page`。多按一次的后果是退出 App——判分页与组结束页按返回都会弹框。
- **`_pending` 省一屏**：编排交回的 `(frame, lines)` 直接排给下一轮（`run_once` 里
  `pending, self._pending = self._pending, None`），第一轮不再重复截图 + OCR。
- **换卡要清现场**：`answer_ctx` / `pending_record` 置 `None`、`state = None`——新卡的第一题与
  上一张卡的最后一题无关，留着 `answer_ctx` 会按旧题去点选项。
- **接线**：`build_session(..., flow_factory=None)`，工厂收 `device`——预览、答题、编排共用同一台
  手机。`RunConfig.supermode`（`default_factory=dict`）承载归一化后的**整段快照**，工作线程只读
  快照、不回调 QML 模型；`ParamsModel.supermode_config()` 交的是副本（`steps` 逐项复制，浅拷贝会
  让调用方 append 改到模型本身）。
- 真机取证摸出两条缺陷，都修在根上：
  1. **空 `package` 会去启动桌面**：`params.json` 里 `package` 默认为空，`launch_app(None)` 的兜底
     是“当前前台包名”，从桌面起跑时前台是 `com.huawei.android.launcher`，`monkey` 直接失败
     （`data="com.huawei.android.launcher"`），链路第一步就断。加 `sm.DEFAULT_PACKAGE`
     （`com.jnbank.jnsg`）：空包名时编排自己兜底，**不让这一层退化成“当前前台”**。顺带
     `go_home(package=...)` 也有了真包名可比，退出到桌面立刻停（修前在桌面上傻按 6 次返回）。
  2. **换卡原地打转**：`Dashboard.pick` 只按“已练习最少”排，三张卡都 0 次时 `next_quiz()` 又点回
     同一张（真机取证：返回一次又进「重点业务」）。`SupermodeFlow._pick` 排除刚离开的那张，
     全部轮过一遍之后才允许重复。
- 验收：**909 tests OK**（869+40：`test_flow` 24 条、`test_session_supermode` 10 条、
  `test_app_core` 2 条、`test_automation` 3 条、`test_qt_models` 1 条）；真机三段
  （`_build/flow_live_check.py`，1080×2310，**从桌面起跑**）：`open()` **38.67s** 点 4 次落在
  `单选题 1/5`、`next_quiz()` **16.69s** 换到「科技法规」、`refresh()` **17.25s**（预算 1/3，
  途中遇到一次“页面还在加载中，再等一轮”）、`go_home()` 19.24s 按 3 次返回停在首页。
- 仍挂账：① CDP 取题通道还没接进答题链路（`data_source=cdp` 现在只影响提示文案），S7 的
  “两条通道都能跑”还差 CDP 那半；② `app_name` / `package` 仍无界面入口（手改 `params.json`）；
  ③ 判分页的「答案解析」区还没读（S7.4 挂账，等答案校验一起做）；④ 挂上 flow 之后的**真机整轮**
  （含点选项、提交、判分）还没跑，留给下一拍联调。

**S7.7 真机整轮**（`v4-s7-supermode-round`，2026-12-01）：把 `_build/batch_regress.py`
加 `--supermode`，按产品路径（QML 外壳 → 设备页 `connectTo` → OCR 预热 → `build_session`
→ `Session.run()`）跑一整轮——验的正是 S7.6 没验的那条缝：**编排与答题的交界**。

- **脚本怎么接**：`make_flow_factory(cfg, rec)` 返回 `(factory, built)`——工厂收 `device`、
  用 `Spine(device, hooks=rec)` 建 `SupermodeFlow`，与 `AutomationModel._make_flow` 同一条
  接线；`built` 留住建出来的那一个，报告直接读 `flow.cards / refreshes / max_refresh`：
  换卡到底有没有发生，只看日志不够硬。`--supermode` 另外做两件事：打开 `params` 副本里的
  `supermode.enabled`（仓库里默认关着，界面才决定开不开）、自动跳过段 B（`open()` 本身要
  40s，两轮里几乎只够进答题页；叫停响应 S6b5 已有 0.2s 的证据）。
- **首轮没过，摸出一条真缺陷**：5 题答完点「完成」→ 日志「本组已结束 → 回仪表盘换一张卡
  → 按一次返回，离开练习页」→ **没有可继续的任务卡**，`flow.cards=1`。现场取证
  （`_build/where_live.py`：只截图 + OCR + 打表，不点任何东西）显示手机停在 `判断题 1/5`
  的**答题页**上——点「完成」之后 **App 自己就跳进了下一张卡的第一题**（组结束页的返回栈
  下面就是新卡的答题页），我们多按的那一次返回把人送回了同一张新卡，`dashboard.read`
  自然读不到卡片，整轮被判成“没有可继续的任务卡”。
- **修法：先看再按，前后各判一次**（`core/flow.py`）：`_turn` 开头先 `spine.look()`，
  `_adopt_new_card()` 若 `sm.quiz_page(lines)` 命中就 `cards += 1` 并把这一屏直接交回
  `Session`（不按返回、不挑卡）；`_leave_quiz` 之后再判一次，兜“按返回之后 App 才跳”的
  时序。`quiz_page` 要题型标签 + 进度，组结束页（「再来一组」）判不出来，所以不会把
  “还没换卡”的那一屏误认成新卡。
- **夹具跟着改**（`tests/test_flow.py`）：加 `END_LINES`（“本组答题已完成” + “再来一组”）、
  `flow_pages_with_end()`（组结束页插在第 5 位，左半亮度 110，避免与既有页撞帧）、
  `finish_group(device)`（只把 `device.index += 1`，模拟“手机走到组结束页”）。新增
  `test_adopts_the_card_the_app_jumped_to`：`start=4` 直接站在答题页上，断言 `backs == 0`、
  `taps == []`、`cards == 1`、日志含“App 已自己进了下一张卡”；两条老用例改从组结束页起跑。
- 验收：**910 tests OK**（909 + 1）；真机整轮 `--questions 10 --supermode`，09:41:56 起、
  09:46:35 收（**4m39s**）：`open()` 从桌面起（学习强行 → 信息技术部 → 我的任务 → 重点业务）
  落 `单选题 1/5`；前 5 题 `question → result` 一路判分 → 点「完成」→ `group_end` → **换卡
  21s**（日志「App 已自己进了下一张卡（单选题 1/5），直接用这一屏」）→ 后 5 题继续判分；
  `flow.cards=2`、`refreshes=0/3`、点击 **34 次**、判分 **10 题**（我方 8 对 2 错，第 5 题
  我方 C / 正确 D、第 7 题我方 A / 正确 C），导出 `screenshots/20261201_094207/`
  （md 3252 B、xlsx 6507 B）。
- 仍挂账：① CDP 取题通道还没接进答题链路（`data_source=cdp` 现在只影响提示文案），S7 的
  “两条通道都能跑”还差 CDP 那半；② `app_name` / `package` 仍无界面入口（手改 `params.json`）；
  ③ 判分页的「答案解析」区还没读；④ 组结束页上的「再来一组」这颗按钮一直没被点过
  （`--questions 10` 走的是换卡这条路），要验得跑“一组 5 题答完就收”的形态。

**S7.8 CDP 取题接入**（`v4-s7-cdp-quiz`，2026-12-01）：把 `core/cdp.py` 从「能读」变成
「真用」——`Session._handle_question` 每轮先 `cdp.quiz()` 读 WebView DOM（`stem` +
`options[].px` 设备像素），命中就**不 OCR、不滚动采集、不点代码块「复制」**、发题文本也不加
「右缘截断」标注；判态、提交、判分、点击仍走 OCR。四类失败（`CdpError` / `ok=False` /
题干空 / 选项 < 2）当场回退 `vision.parse_page()`，整轮不断。

- **接线**：`build_session(..., cdp=None)` 按 `RunConfig.supermode.data_source == "cdp"` 造
  `Cdp(adb, hooks)`（显式注入优先，其他来源为 `None`）；`Session.run()` 的 finally 调
  `_close_cdp()`（关 WS + `adb forward --remove`，收尾异常只记一行）——真机连跑十轮也不
  留残留转发。`_build/batch_regress.py` 加 `--data-source {ocr,cdp}`：报告单列「CDP 取题
  （命中 N 次 / 回退 M 次）」，**有回退或 DOM 命中不足判不通过**。
- **测试**：`tests/test_session_cdp.py` 13 条（DOM 命中点 px 坐标、四类回退各自的日志、
  无 cdp 时老路径一字不变、收尾只关一次、脏 label/`px` 形状过滤）；`test_app_core` 3 条
  （按 `data_source` 造 Cdp、其他来源为 None、显式注入优先）；**926 tests OK**。
- **真机首两轮暴露一条真缺陷**：CDP 通道命中 9/9、11/11、回退 0，导出题干干净（无
  「[题目：]」、无重复字母、判断题 2 选项正常），但两轮都在「卡二」某题连续三次
  「没等到新回复（页面上还是上一题的答案）」→ 撞 `AI_ANSWER_MAX_MISS=3` 停机
  （判分 6/10、8/10）。同参数换 OCR 通道对照轮 10/10 通过、无该日志。
- **取证定案**（`_build/doubao_gap_diag.py` 逐帧摊 `stop/字数/条数/尾巴`；
  `_build/doubao_node_diag.py` dump 助手节点属性）：豆包**每条回复 1 秒就到**，缺陷在
  「怎么认出新回复」——① 豆包把老节点摘掉，助手消息**条数涨到 4 就不再涨**；② 相邻两题
  答案相同时（第 5 题 B、第 6 题也 B）文本一字不差 → `_FreshProbe` 把新回复当旧文本，
  空等 15s 后算一次 miss，重发三次停机。题干越干净越容易连着撞同类题。
- **修法两条（都修在根上）**：① `pagejs.probe_js` 多读 `id`（最后一条助手消息的
  `data-message-id`，站点没有就给空串）→ `wait.Probe.msg_id` → `_FreshProbe` 把「编号
  变了」也算新回复，条数触顶/文本相同都能认；② `BrowserAnswerSource` 在「超时 + 没新
  文本 + 页面仍在生成（还挂着停止键）」时再宽限一轮（`GRACE_ROUNDS=1`），别把慢回答
  算成 miss。配套 7 条新测试（宽限 3 条、消息编号 2 条、解析 2 条）；**933 tests OK**。
- **验收**（复跑同一套整轮，`--questions 10 --supermode --data-source cdp`）：
  ① `10:41:51–10:46:27`（4m36s）：判分 **10/10**、CDP 命中 **10**、回退 **0**、首题 297ms
  其后 0~16ms（含一道 **5 选项**题）、进卡 2 张、点击 34 次，导出
  `screenshots/20261201_104151/`（md 2699 B、xlsx 6655 B），答对 5/10；
  ② `10:47:51–10:52:30`（4m39s）：判分 **10/10**、CDP 命中 **10**、回退 **0**、首题 281ms
  其后 0~16ms（题型含单选/多选/判断，多选 4 题）、点击 38 次，导出
  `screenshots/20261201_104751/`（md 3937 B、xlsx 7110 B），答对 7/10。两轮都**没有**
  「没等到新回复」，也没有任何回退。
- 仍挂账：① 判分准确率随题目批次波动（本轮 5/10 与 7/10，此前 OCR 对照 8/10）——属既有
  挂账「AI 对内网制度细节的准确率」，多选漏选（我方 A / 正确 AB、ACD）也是这一条，工具链
  只保证「题没读错、字母点对」；② 判分页的「答案解析」区仍未读；③ 组结束页的「再来
  一组」仍没点过；④ `app_name` / `package` 仍无界面入口。

**S8 断线自愈**（`v4-s8-reconnect`，2026-12-01）：手机掉线不再当场停机——先暂停、等它回来、
重建通道、**从当前题继续**；等过 `reconnect_timeout_min`（默认 10 分钟）才真停，已导出的记录
都留着。

- **三层分工**（沿用 S7 的“谁管什么”）：`core.device.Device` 回答“这一帧为什么没拿到”
  （`offline` 只由 `core.reconnect.looks_offline()` 判，锁超时 / 解码失败不置位）；
  `core.reconnect.Reconnector` 回答“要不要等、等多久、多久试一次”（`list_devices` 每 2s
  看一次、`adb reconnect` 每 15s 试一次，时钟 / 等待 / 停止信号全注入，测试一秒都不真睡）；
  `Session` 只夹在中间：看到 `offline` → 置 `PAUSED_OFFLINE` → `wait_online()` → 重建 CDP
  → 重新截图继续本题。
- **掉线判定靠关键词而不是异常类型**：同一件事在 adb 侧有好几种面孔，真机见过的写法都收进
  `_OFFLINE_RE`——`device offline`、`no devices/emulators found`、`device 'XXX' not found`、
  `device not found`、`device unauthorized`、`error: closed`。反过来“截图数据解码失败”
  “等 adb 锁超时”仍按原来的连续失败计数处理：不能因为一次卡顿就空等十分钟。
- **恢复后不用额外代码就能续答**：`_handle_question` 本来就把本题的答案放进 `answer_ctx`、
  并记下已点过的字母（`_same_row_tapped` 还有反选保护），所以“暂停 → 恢复”只是让那一轮
  重跑一遍：答案复用、已点的字母跳过。只有 `_wait_and_submit` 成功后才清 `answer_ctx`——
  那时已经是下一题了。`_rebuild_channel()` 只在 `cdp` 非空时 `close()` + `open()`，重开失败
  只记一行、这一程改用 OCR 解析。
- **超能模式两处空屏要分清“掉线”与“没卡”**：`_enter_supermode` 的 `flow.open()` 与
  `_supermode_turn` 的空帧，原样走都会在换卡时把掉线判成“进不去 / 没有可继续的任务卡”
  当场停机；两处都补了 `device.offline` 分支先 `_handle_device_lost()`，等回来再重试一次。
- **规格里“预览失败不再 `stop_task`”这条不用改**：V4 代码里**没有** `stop_task`——S6b-6 已把
  预览改成退避重试（`ui/preview_source.py`），S8 只补答题线程这一侧。
- **参数与界面**：`config.RECONNECT_POLL_S=2` / `RECONNECT_TRY_S=15` /
  `DEFAULT_RECONNECT_TIMEOUT_MIN=10`；`RunConfig.reconnect_timeout_min`（frozen 快照）与
  `params.reconnect_timeout_min`；设置页新增「断线自愈」卡（`掉线后最多等待` 1~60 分钟滑条）；
  状态机加 `PAUSED_OFFLINE` / `RECONNECTING`，状态胶囊显示“设备离线，正在重连 (n)”，
  `stats["reconnect"]` 懒加键、`AutomationHooks.on_stats` 单发 `_reconnectRequested(int)`。
- **规格里那条验收手段在本环境失效**（真机取证，两次整轮都白跑）：`adb kill-server` 之后
  adb 客户端**自己**把 daemon 拉起来——`_build/adb_kill_probe.py` 8 轮（杀完立刻截图）全是
  `rc=0`、png 307KB，只是慢到 **5.7s**，stderr 只有 `* daemon not running; starting now at
  tcp:5037` / `* daemon started successfully`；两次整轮（6 题、`--kill-adb`）判分 6/6、
  0 行断线痕迹、状态序列里没有 `paused_offline`。改用 `adb usb`（重启设备端 adbd）：
  `_build/adb_usb_probe.py` 3 轮实测设备真的从 `adb devices` 消失 **0.5~0.75s**，截图报
  `error: closed` / `error: device '46HDU…' not found`（两条都在 `_OFFLINE_RE` 里），停手后
  0.5s 自己回来、设备上的 App 不受影响。
- **验收脚本跟着改**：`_build/batch_regress.py` 加 `--bounce-usb <秒>` + `--bounce-for`
  （默认 12s，每 0.5s 一次连着重启 adbd，撑出连续掉线窗口），报告单列「断线自愈」段并统计
  “掉线 N 轮、重连 M 次”；`--kill-adb` 降为对照。
- 真机整轮（`--questions 6 --supermode --bounce-usb 90 --bounce-for 12`，13:47:55 →
  13:51:16，**3m21s**）：13:49:25 起连着重启 adbd **19 次**（其中 15 次设备已不在），三次
  掉线全被接住——状态序列 `question → result → question →` **`paused_offline →
  reconnecting` ×3** `→ result → …`；每轮日志都是「截图拿不到：设备离线，暂停答题，等它
  回来（最多 10 分钟）」→「设备离线，正在重连（第 1 次，已等 0s）」→「设备已恢复（等了
  5s / 5s / 4s，重连 1 次），继续本题」→「设备已回来，重新截一屏继续当前题」；判分仍
  **6/6**、进卡 2 张、点击 22 次、导出 `screenshots/20261201_134755/`（md 1574 B +
  xlsx 6030 B）。
- **一个口径写清**：日志里的“第 n 次”和 `stats["reconnect"]` 都是**本轮掉线内**的计数
  （每次掉线重新从 1 数，UI 就显示“正在重连 (n)”），所以三轮各 1 次、
  `stats={'answered': 6, 'reconnect': 1}`；报告另按日志行统计“重连 M 次”。
- 测试：`tests/test_reconnect.py` 12 条（判定 / 轮询 / 超时 / 叫停）、`tests/test_device.py`
  4 条（`offline` 只认掉线）、`tests/test_session_reconnect.py` 13 条（新建：注入式重连器 +
  `StubCdp` 覆盖“恢复后重建通道”、超时置停但导出已 finalize、用户自己叫停不冒称设备没回、
  同一题复用答案且不重复点）、`test_automation` 3 条（状态文案 / (n) / 快照带参数）、
  `test_qt_pages` 1 条（滑条回写）；**966 tests OK**。
- 仍挂账：① 只验了 adbd 重启这一类掉线，真实拔插 USB、无线 adb 断连没验过；② 掉线若发生在
  “等 AI 回答”那段窗口里，那时没有截图，要等下一次截图才发现——不影响正确性，只是发现得晚
  几秒；③ `app_name` / `package` 仍无界面入口、判分页「答案解析」仍没读，属既有挂账。

### S8 断线自愈（功能 6b）

- 状态机加 `PAUSED_OFFLINE / RECONNECTING`，UI 显示"设备离线，正在重连 (n)"
- 预览失败不再 `stop_task`，只置暂停；`adb devices` 轮询 2s、`adb reconnect` 每 15s，超过 `reconnect_timeout_min`（默认 10 分钟）才真停并保留已导出记录
- 恢复后：重建 forward（若走 CDP）→ 重新截图 → **从当前题继续**（`_answer_ctx` 保留；点击已发出则先判分页确认再决定是否重点）
- 验收：运行中 `adb kill-server` 再 `start-server`，任务自动恢复继续，日志时间线正确

### S9 打包发版 V4.0

- `tools/build.py`：PyInstaller spec，`onedir` 默认 / `--onefile` 可选；收集 Qt 插件、WebEngine resources、`models/rapid`、`adb/`
- 以 S3 3.4 验证过的 `tools/build_smoke.py` 为基线扩到全应用，`excludes` 砍 paddle / torch / matplotlib / pandas → 预期 ~800MB 降到 ~300MB
- 冒烟清单：启动 → 连设备 → 预览 → 跑 1 题 → 浏览器登录态 → 导出 md/xlsx
- 版本 V4.0、CHANGELOG、README、sync_release → develop 提交 → main 合并 `Release v4.0.0` → tag → `gh release create`

---

## 5. 每步固定节奏（四拍）

1. **实现** —— 只碰该阶段声明的文件
2. **自动测试** —— `python -m unittest discover -s tests` + 该阶段专项工具（replay / bench / smoke）
3. **真机验收** —— 需要人工点屏幕的（S2/S5/S6/S7/S8）提前说清要用户做什么
4. **存档** —— `python tools/snapshot.py v4-sN-<名字>` + sync 到 `feature/v4` 提交并打 `v4-sN-<名字>` 标签

汇报格式固定三项：**验收清单逐条打勾 + 实测数据（耗时/成功率）+ 与预期不符的地方**。

### 备份纪律（用户明确要求）

- **只增不删**：即使已同步 git、即使下一步已通过测试，本地 zip 与 git 提交/标签**全部保留**
- 本地：`_snapshots/v4-s*.zip`（`snapshot.py` 拒绝覆盖同名）
- git：`feature/v4` 分支每步一次提交 + 一个 `v4-sN-*` 标签（标签不移除、不重写历史）
- 任何一步都可独立回退：`Expand-Archive _snapshots/v4-sN-*.zip` 到空目录即为该步完整可跑源码

---

## 6. 风险与兜底

| 风险 | 兜底 |
|---|---|
| QML 重构中途不可用（直接替换 Tk） | S0 zip 独立可跑；S4 留 Tk 适配器；最坏从 `v4-s0-baseline` 重启 V4 路线 |
| RapidOCR 对 WebView 小字召回不如 Paddle | `ocr_upscale=2` 补偿 + 保留 `paddle` provider 作 A/B 对照，S9 才彻底删 |
| onefile 在新引擎下仍打不出可运行的 exe | 3.4 的 onedir 兜底；再不行 S9 只发 onedir / 源码，不影响功能（paddle 已卸载） |
| 各 AI 站点 DOM 改版 | 选择器全在 params.json，用户可自改，不必等发版 |
| 超能模式的 App UI 一改就废 | 它就是可丢弃的额外功能；`enabled=false` 即回经典模式 |
| 断线自愈恢复后重复答题 | 恢复前先判页面状态（判分页/答题页）再决定继续还是重点 |

---

## 7. 待办中的实现细节备忘

- `tools/sync_release.py` 的 `SOURCE_FILES` 原是硬编码白名单，**S1 已扩展**：新增 `SOURCE_DIRS=("core",)` 递归同步包目录（`.py/.json/.md`，跳过 `__pycache__`）；**S5.1 起为 `("core", "ui")` 且 `SYNC_EXTS` 加了 `.qml`**——QML 是界面本体，漏同步就是双击即白窗；**S5.2 再加 `SYNC_NAMES=("qmldir",)`**：`qmldir` 没有扩展名却必须进包（它声明 `Theme` singleton），漏了就是 `Theme.* 全部解析失败`
- `config.APP_VERSION` 与 `params.json.app_version` 两处需同步（S9 升版本时）
- 从 S1 起把 `sync_release.py` 拆成两层：**用户可见的发布目录**只收白名单源码；**git 仓库镜像**额外包含 `docs/`、`tests/`、`tools/`，保证 git 侧是完整工作树备份
- `.gitignore` 的 `_*.py` / `_*.npy` / `_*.png` 必须写成 `/_*.py` 等**根目录锚定**形式：不锚定会匹配任意层级，把 `core/__init__.py`、`tests/__init__.py` 一起忽略，git 侧克隆后直接 import 失败（S1 已修；后续新增 `ui/` 包不会再撞）
- `tools/` **永远不能加 `__init__.py`**：它是命名空间目录，一旦变成常规包就会遮蔽 paddleocr 自带的 `tools` 包（`paddleocr/paddleocr.py` 内部 `from tools.infer import predict_system`），`import paddleocr` 直接崩。连带约束：`tools/*.py` 只能当脚本跑（`python tools/x.py`）或被测试用 `importlib.util.spec_from_file_location` 按路径加载

---

## 8. 备份台账

| 标签 | 时间 | 内容 | 本地 zip | git 标签 | 备注 |
|---|---|---|---|---|---|
| `v4-s0-baseline` | 2026-11-20 | V3.4 全部源码 25 文件 | `_snapshots/v4-s0-baseline.zip`（78.3 KB，sha256 `3b408881…e04064`） | `v4-s0-baseline` | 验收：解压后 10 个模块全部可导入，版本 `大扫除小助手 V3.4` |
| `v4-s1-testing` | 2026-11-24 | 44 文件（新增 `core/`、`tests/`、`tools/`、`docs/`；含 9 个夹具） | `_snapshots/v4-s1-testing.zip`（113.1 KB，sha256 `d93db6ab…efb8cb9`） | `v4-s1-testing` | 验收：解压后 28 tests OK、`import ocr_app/core.state/core.overlay` 通过；replay 9/9 端到端一致；叠加层证据在 `_snapshots/v4-s1-overlays/` |
| `v4-s1-band` | 2026-11-24 | 46 文件（S1 + `core/band.py`、`tests/test_band.py`） | `_snapshots/v4-s1-band.zip`（117.7 KB，sha256 `dbd386d6…11a0c79`） | `v4-s1-band` | 验收：39 tests OK（+11 竖带自适应）、replay 9/9 不变；竖带只在 `q_longpage` 触发，结果一致 |
| `v4-s2-export` | 2026-11-24 | 49 文件（新增 `core/exporter.py`、`tests/test_exporter.py`、`tests/test_records.py`；改动 `automation/ocr_app/app_state/ui_panels/requirements`） | `_snapshots/v4-s2-export.zip`（127.3 KB，sha256 `f9ee90a9…9a10ad`） | `v4-s2-export` | 验收：61 tests OK；解压后同样 61 tests OK；离线样例在 `_snapshots/v4-s2-export/sample/`；真机 3 题待跑 |
| `v4-s2-export-b` | 2026-11-24 | 49 文件（补丁：`core/state.py` 相邻框取答案、`vision._correct_answer` 标签行重认；`tests/test_state.py` +10） | `_snapshots/v4-s2-export-b.zip`（131.1 KB，sha256 `006cd0ee…89c1b`） | `v4-s2-export-b` | 验收：70 tests OK；同一批 10 张真实判分页 **10/10** 取到正确答案（补丁前 0/10） |
| `v4-s2-export-c` | 2026-11-24 | 53 文件（新增 `tools/backfill_answers.py`、`tools/__init__.py`、`tests/test_backfill.py`；`core/exporter.py` 加 `rewrite`） | `_snapshots/v4-s2-export-c.zip`（138.7 KB，sha256 `2b8358c8…24fe924`） | `v4-s2-export-c` | 验收：81 tests OK；`screenshots/20261124_141353` 10 题空答案 **10/10 回填**，md 表头创建时间未变 |
| `v4-s2-export-d` | 2026-11-24 | 53 文件（xlsx 加「答案内容」列：`core/exporter.answer_content`；回填工具加 `--rewrite-only`；`tests/test_exporter.py` +6、`test_backfill.py` +1） | `_snapshots/v4-s2-export-d.zip`（141.6 KB，sha256 `cd1aefcc…a70980`） | `v4-s2-export-d` | 验收：88 tests OK；存量批次重写为 **11 行 × 6 列**，答案内容全部填上 |
| `v4-s2-export-e` | 2026-11-24 | 53 文件（列序对调：`答案内容` 换到第 5 列、字母列改名「正确选项」；`core/exporter.py` 表头/列宽/行序 + 测试列号） | `_snapshots/v4-s2-export-e.zip`（141.9 KB，sha256 `c13b67e7…e25156d`） | `v4-s2-export-e` | 验收：88 tests OK；存量批次重写后末两列为「错误 / B」这类组合 |
| `v4-s3-spike` | 2026-11-24 | 54 文件（新增 `tools/spike_ocr.py`、`docs/S3_OCR_SPIKE.md`；**删** `tools/__init__.py` 修复 paddleocr 遮蔽；`docs/V4_PLAN.md` 补 S3 0 步实测 + 3.0b~3.3 细分） | `_snapshots/v4-s3-spike.zip`（149.5 KB，sha256 `36db82fb…47920d`） | `v4-s3-spike` | 验收：88 tests OK；`import paddleocr` 恢复（2.6.1.2）；44 张真图对比完成：加载 0.4s vs 3.3s、同分辨率慢 2.7 倍、判分页 9/10 一致（差异题 rapid 更好） |
| `v4-s3-gold` | 2026-11-24 | 57 文件（新增 `tools/check_gold.py`、`tests/fixtures/gold/answers.json`、`tools/ocr_smoke.py`、`tools/build_smoke.py`；`tools/snapshot.py` 排除 `models/_build`；`tests/__init__.py` 注明不递归；`docs` 两处补 3.0b/3.0c） | `_snapshots/v4-s3-gold.zip`（165.3 KB，sha256 `0c54a40f…48b63f`） | `v4-s3-gold` | 验收：88 tests OK；金标 9 条四口径：`full` 5/8·6/8 → `vision`（现状）6/8·6/8 → `auto`（3.2 候选）**8/8·7/8**；onefile 85.9MB / `rc=0` / 冷启 7.2s / 无残留 = **通过**；证据在 `_snapshots/v4-s3-gold/`（8 份 gold 日志 + onefile 日志 + report.txt）；`models/rapid/*.onnx` 不进 zip（15MB，可由 wheel 重建） |
| `v4-s3-band-gate` | 2026-11-25 | 58 文件（`core/band.py` 新增 `expected_slots`/`options_complete`/`prefer_new`/`letters_continuous`；`vision._parse_page` 改门槛；`tools/replay.py`、`tools/check_gold.py` 共用同一份并删本地副本；新增 `tests/test_parse_page.py`、`tests/test_band.py` +12；`docs` 两处补 3.2 第一刀） | `_snapshots/v4-s3-band-gate.zip`（168.9 KB，sha256 `106e7171…53a655`） | `v4-s3-band-gate` | 验收：**107 tests OK**（+19）；金标产品路径（`--mode vision`）rapid 6/8 → **8/8**、paddle 6/8 → 7/8；判断题不多跑竖带、齐 4 个直接返回；残留：补竖带页面 rapid 7.4~8.5s、超长题 20s（留给 3.2 降本） |
| `v4-s3-tail-probe` | 2026-11-25 | 58 文件（`core/band.py` 加 `probe_tail_slot`/`row_gap`/`next_slot_span`/`needs_tail_probe`；`vision._parse_page` 接末行探针；`tools/replay.py`、`tools/check_gold.py` 复用同一份；`tests/test_band.py` +9、`tests/test_parse_page.py` +4；`docs` 两处补） | `_snapshots/v4-s3-tail-probe.zip`（173.3 KB，sha256 `0d3ddaad…cfb2160`） | `v4-s3-tail-probe` | 验收：**120 tests OK**（+13）；探针成本 rapid 654~807ms/页（9 条合计 5.1s）、paddle 18~60ms（0.25s）；金标命中与分支均不变（rapid 8/8、paddle 7/8）→ **无新增误报**；像素密度与 rec-only 两条便宜路已实测否定；五选一真图待补 |
| `v4-s3-ocr-provider` | 2026-11-25 | 63 文件（新增 `core/ocr/{base,paddle_engine,rapid_engine,__init__}.py`、`tests/test_ocr_provider.py`；`ocr_engine.py` 降为 25 行薄壳；`vision`/`ai_bridge`/`tools/{replay,check_gold,spike_ocr}` 改吃扁平协议；`params.json` 加 `ocr_engine`+`ocr_engine_options`；`ocr_app._write_params` 改 merge 原文件；`docs` 两处补 3.1） | `_snapshots/v4-s3-ocr-provider.zip`（182.6 KB，sha256 `7514772e…24dc5772`） | `v4-s3-ocr-provider` | 验收：**139 tests OK**（+19）；金标 `vision` rapid 8/8、paddle 7/8，`full` rapid 5/8（与补丁后逐条一致，连 band 分支一致）→ 抽 provider 不改识别质量；`params.ocr_engine` 切 rapid/paddle 双向实跑通（加载 0.5s / 20.2s）；证据 `_snapshots/v4-s3-ocr-provider/`（6 份日志 + report） |
| `v4-s3-motion-cache` | 2026-11-25 | 65 文件（新增 `core/ocr/roi.py`、`tests/test_ocr_roi.py`；`core/band.pick_band_slots` 加 `known` 短路；`vision._ocr_frame` 加帧级缓存、新增 `_ocr_region` 并让 `_detect_slots` 走它；`tools/{check_gold,replay}` 补 `known`；`tests/{test_band,test_parse_page}` +6；`docs` 两处补 3.2 实测） | `_snapshots/v4-s3-motion-cache.zip`（190.6 KB，sha256 `466bfce2…9e0a99d`） | `v4-s3-motion-cache` | 验收：**160 tests OK**（+21）；金标 rapid 8/8、paddle 7/8、`full` 5/8 三条全不变；超长题 **17934 → 8716ms**（-51%）；帧缓存 1419 → **17ms**（82x）；补竖带页面 5.0~6.1s、单图 ≤1200ms **未达成**（det 面积由宽高比定，整页裁剪/竖带补白/纵裁/折叠四条路全部实测否证）；证据 `_snapshots/v4-s3-motion-cache/`（5 份探针日志 + report） |
| `v4-s3-bench` | 2026-11-25 | 67 文件（新增 `tools/bench_ocr.py`、`tests/test_bench_ocr.py`；`core/ocr/rapid_engine` 拆出 `impl_kwargs` 并把 `limit_side_len` 映射到 `det_limit_side_len`；`tools/check_gold.make_ocr` 可覆盖旋钮；`tests/test_ocr_provider.py` +4；`docs` 两处补 3.3 并**纠正 3.2 的 det 预处理公式**） | `_snapshots/v4-s3-bench.zip`（202.7 KB，sha256 `7e86dad4…bf20c9ba`） | `v4-s3-bench` | 验收：**180 tests OK**（+20）；金标 rapid **8/8** vs paddle 7/8（行数 18.4 vs 19.9）；单题 1147 → 3492ms（**3.05x，未达成**，根因 rec 固定 1.8~1.9s）；档位曲线 320~736 全 8/8、中位 2350→1732/1906/1882/1824ms，补竖带页面 5343~6403 → 3967~4538ms；纯净 venv（无 paddle）`ocr_smoke` 22 行 OK、`main.py` 窗口起得来（默认 params 预热失败但 app 不崩，`--rapid` 则 0.7s 就绪）；证据 `_snapshots/v4-s3-bench/`（16 份日志/脚本 + report） |
| `v4-s3-default-rapid` | 2026-11-25 | 67 文件（**默认引擎翻到 rapid**：`core/ocr/__init__.py` 的 `DEFAULT_ENGINE`、`params.json` 的 `ocr_engine`；`tests/test_ocr_provider.py` 的 EngineNameTest 改新口径；`ocr_app.py` 头注释纠正；`docs` 两处补去默认值 + onefile 复验） | `_snapshots/v4-s3-default-rapid.zip`（203.4 KB，sha256 `990ebf64…05366f3c`） | `v4-s3-default-rapid` | 验收：**180 tests OK**；默认参数下窗口 0.46s、预热 0.5s、实例 `RapidEngine`、`screen-1` 15 行；未知引擎名回落 rapid，写 `paddle` 仍能回退；onefile 复验 **85.9MB / rc=0 / 墙钟 7.9s / 22 行 / 无残留**（与翻默认值前一致）；证据 `_snapshots/v4-s3-default-rapid/` |
| `v4-s3-evidence-switch` | 2026-11-25 | 68 文件（**真机 det 档位 A/B + 取证开关**：`vision.py` 记 `_last_ocr` 并加 `_ocr_note`/`_save_question_shot`；`automation.py` 状态日志带耗时、新题存 `q###` 截图；`ocr_app.py` 启动打引擎与旋钮、`save_questions` 进 RunConfig；`ui_panels.py` 加「保存每题题目截图（排错用）」；`app_state.py` 补字段；`docs` 两处「接受现状」定稿 + 3.3 补真机 A/B 与取证开关） | `_snapshots/v4-s3-evidence-switch.zip`（206.0 KB，sha256 `5664527c…c9f1b16c1`） | `v4-s3-evidence-switch` | 验收：**187 tests OK**；真机 10 张判分页 736/640/448 中位 **1578/1484/1491ms**、文本 0/10 页有差异 → **默认仍 736**；UI 自检窗口 0.42s、三开关与回写正常；证据 `_snapshots/v4-s3-evidence-switch/` |
| `v4-s3-real-run2-fix` | 2026-11-25 | 69 文件（**真机第二轮三类丢字 + 判分页补读**：`quiz_parser` 新增 `_fill_orphans`、`_clean_option_text` 反复剥前缀 + 削孤立点号、窄框带前缀保留文本；`automation` 新增 `_reveal_correct_answer`；`tests` +9（新 `test_parse_option_recovery.py` + `test_records.RevealAnswerTest`）；`docs` 3.3 补真机 A/B 补正与本轮修复） | `_snapshots/v4-s3-real-run2-fix.zip`（210.9 KB，sha256 `622582d9…26b6140e`） | `v4-s3-real-run2-fix` | 验收：真机 10 页回放 **10/10 页选项文本齐全**（修复前 q003 A 空、q006 A/C 缺、D 行全带残渣）；金标 rapid **8/8**、题干相似度 1.000；**196 tests OK**；det 档位 RGB 重跑 20 页：题目页 1323/1497/1324ms、判分页 1724/1833/1914ms、文本 0/20 页差异 → 默认仍 736；证据 `_snapshots/v4-s3-real-run2-fix/` |
| `v4-s3-ai-answer-miss` | 2026-11-25 | 70 文件（**AI 侧裸字母答案读不出**：`config` 加 `AI_RETRY_TIP`/`AI_ANSWER_MAX_MISS`；`ai_bridge` 抽 `_grab_ai_page`、`_send_question_to_ai` 支持换问法、新增 `_save_ai_page_shot`、`_wait_ai_answer` 补 stop 判断；`automation` 新增 `_note_answer_miss` 并接进答题分支；`ocr_app` 题目截图日志补 ai 开头；新增 `tests/test_ai_bridge.py` 9 条；`docs` 3.3 补本轮回放与否定结论） | `_snapshots/v4-s3-ai-answer-miss.zip`（216.2 KB，sha256 `e4bca2c9…e97a1bea`） | `v4-s3-ai-answer-miss` | 验收：真机页面截图回放——原图 1x 读到 `C`、`答案：C` 改写读到 `C`、空页存图成功；放大 1.25/1.5 无益、2x 反而丢 C（故不走放大）；金标 rapid **8/8**、相似度 1.000；**205 tests OK**（+9）；证据 `_snapshots/v4-s3-ai-answer-miss/`（report + 4 份探针/回放日志 + 测试与金标输出） |
| `v4-s3-option-text-clean` | 2026-11-25 | 71 文件（**选项文本三处漏网**：`quiz_parser` 抽出 `OPTION_NOISE` 并把中点 `·•・`/引号 `"'“”‘’` 并进 `LEAD_JUNK_SPACE_RE` 与 `LEAD_JUNK_PREFIX_RE`、新增 `_strip_option_tail` 削题干尾部的选项行（`parse_question_page` 改薄包装）；`automation` 新增 `_note_option_texts` 提示题面残缺并接进答题流程；`tests/test_parse_option_recovery.py` +5、新增 `tests/test_option_warning.py` 4 条；`docs` 3.3 补本轮） | `_snapshots/v4-s3-option-text-clean.zip`（219.7 KB，sha256 `e09326db…bf1fd8b4b`） | `v4-s3-option-text-clean` | 验收：真机第三轮 20 题 **18 对 2 错**、AI 侧 **0 次失败**（换问法/早停/取证均未触发）；两轮共 40 页回放 `JUNK` 4 → **0**（只剩 q005/q015 题面自身的 `conf`/`txt` 重复文本），q017 题干不再带 A 选项尾巴；**214 tests OK**（+9）；金标 rapid **8/8**、相似度 1.000；证据 `_snapshots/v4-s3-option-text-clean/` |
| `v4-s3-row-fit` | 2026-11-25 | 71 文件（**选项行距拟合崩塌 + 三类行首残段**：`quiz_parser` 把 `len(ys_pairs) >= 3` 改为 `>= 2` 修「只认到 A/D 两个字母框时行距放大三倍」、新增 `LEAD_PUNCT_RESIDUE_RE` 削全角标点残段、新增 `_append_text` 防同一段字拼两遍、`_clean_qline` 补收尾括号 `］〗」`；`tests/test_parse_option_recovery.py` +7（含 q001 几何回归）；`docs` 3.3 补本轮） | `_snapshots/v4-s3-row-fit.zip`（222.7 KB，sha256 `5f2eb75d…b14846c4`） | `v4-s3-row-fit` | 验收：真机第四轮 5 题 **4 对 1 错**（唯一错题 Q1 是选项文本整段错位，修后 A/B/C/D 全部归位）；**221 tests OK**（+7）；金标 rapid **8/8**、相似度 1.000；全存档 **75 页**回放 `EMPTY`/`JUNK` 全 0；修复后的真机复验待下一轮；证据 `_snapshots/v4-s3-row-fit/` |
| `v4-s3-row-fit-b` | 2026-11-25 | 71 文件（**判分页复核后补的三道兜底**：`automation` 新增 `_note_option_rows`（两个选项点击坐标重合就告警）与 `_same_row_tapped`（同一行不再点第二下，免得反选）、点击日志带坐标、`作答对比` 后多一行“实际点击的字母是…”；`config` 新增 `SAME_ROW_X/Y = 60/40`；`ocr_app` 初始化 `_last_tapped`；`tests/test_option_warning.py` +4；`docs` 3.3 补判分页口径） | `_snapshots/v4-s3-row-fit-b.zip`（224.8 KB，sha256 `8b551633…a21f93dc`） | `v4-s3-row-fit-b` | 验收：用户提供判分页截图证明“红底 = 我选的”，Q1 屏幕上只有 **D** 被选中（A/B 同行点两下反选、C 落在 D 行），与修复前的坐标日志 `{'B': (540,752), 'A': (540,753), 'C': (540,1450), 'D': (540,1451)}` 完全对得上；**225 tests OK**（+4）；金标 rapid **8/8**、相似度 1.000；证据 `_snapshots/v4-s3-row-fit-b/`（report + 判分页截图 + 测试/金标/导入日志） |
| `v4-s3-short-option` | 2026-11-25 | 71 文件（**短选项被当成水印窄框丢文本**：真机第五轮 Q5 因 C 字母框未识别 + `退休返聘人员` 只有 295px（阈值 324px）而被丢弃，选项 C 成空、AI 少答一个；`quiz_parser` 回填分支的宽度判据加 `or r["x0"] > band_right`，宽度筛选只留给竖带内行；`tests/test_parse_option_recovery.py` +1（q005 几何回归）；`docs` 3.3 补本轮） | `_snapshots/v4-s3-short-option.zip`（226.7 KB，sha256 `36ce6599…f27b546f`） | `v4-s3-short-option` | 验收：真机第五轮 5 题 **4 对 1 错**（Q1/Q2 判断 A、Q3 单选 C、Q4 单选 D 全对，Q5 多选 ABD vs 标答 ABCD）；本轮点击坐标 753/916/1079/1242、823/985/1217/1380 全部互不相同（上一拍行距修生效），同行反选未再现；**226 tests OK**（+1）；金标 rapid **8/8**、相似度 1.000；全存档 **80 页** `EMPTY` 全 0；证据 `_snapshots/v4-s3-short-option/`（report + q005 图 + probe/audit/测试/金标/日志） |
| `v4-s3-dot-residue` | 2026-11-25 | 71 文件（**第六轮：工具链无错 + 行首点残渣**：`quiz_parser` 新增 `LEAD_DOT_CJK_RE` 削“点后紧跟中文”的行首 ASCII/全角点（q003 的 `.正确`），`.NET 框架` 保留；`tests/test_parse_option_recovery.py` +2；`docs` 3.3 补“判断题制度细节题是 AI 知识错”的可观测特征与本轮未做项） | `_snapshots/v4-s3-dot-residue.zip`（228.2 KB，sha256 `073605f7…3d5859b`） | `v4-s3-dot-residue` | 验收：真机第六轮 5 题 **3 对 2 错**（Q2 单选 B、Q3 判断 A、Q4 多选 ABCD 对；Q1/Q5 两道判断题标答均为 B 而 AI 答 A）；判分页红底证实点击落点正确、题面完整 → 错在 AI 制度知识，非工具链；**228 tests OK**（+2）；金标 rapid **8/8**、相似度 1.000；全存档 **85 页** `EMPTY`/`DOT` 全 0；证据 `_snapshots/v4-s3-dot-residue/`（report + 两张判分页红底图 + 日志/审计/测试/金标） |
| `v4-s3-closeout` | 2026-11-25 | 73 文件（**S3 收尾一拍**：`quiz_parser` 新增 `_extend_tail_options` 与 `MAX_OPTION_LETTERS=8` 做五选一宽容；新增 `tools/audit_screens.py` 与 `tests/test_audit_screens.py`；`tests/test_parse_option_recovery.py` +4；`docs` 新增 3.5 阶段小结与 §9 下一步待办） | `_snapshots/v4-s3-closeout.zip`（238.8 KB，sha256 `e3a645f2…7843e9fa`） | `v4-s3-closeout` | 验收：**248 tests OK**（+20）；金标 rapid **8/8**、相似度 1.000；审计工具最近三批 30 张 `EMPTY`/`JUNK`/`DOT`/`DUP`/`GAP`/`NOCORRECT` 全 0；docs 3.5 里的“232 tests / 30 张”是落笔时点，下一行 `-b` 补齐全存档数字 |
| `v4-s3-closeout-b` | 2026-11-25 | 73 文件（**只补全审计数字**：3.5 的“232 tests / 最近三批 30 张”改为“248 tests / **11 批 176 张** + 2 处 `NOCORRECT` 的定因”；代码与上一行完全相同） | `_snapshots/v4-s3-closeout-b.zip`（239.1 KB，sha256 `80d6ecdd…b317f5`） | `v4-s3-closeout-b` | 验收：248 tests OK；金标 rapid **8/8**；全存档审计 176 张 `EMPTY`/`JUNK`/`DOT`/`DUP`/`GAP` 全 0，2 处 `NOCORRECT` 都是“答案行被切在屏外”（130850/133121 的 006，真机有下滚兜底，后 5 批 md **0 处**）；证据 `_snapshots/v4-s3-closeout/`（report + 测试/金标/审计三份输出） |
| `v4-s4-preflight` | 2026-11-25 | 99 文件（**S4.0 前置夹具**：`core/hooks.py` 四回调契约 + `emit` 容错；`tests/fakes.py`（`FakeAdb`/`RecordingHooks`）；`tests/fixtures/replay/`（manifest + 10 张真机 png + 10 份 OCR 录制）；`tests/__init__.py` 加 `load_replay()`；新增 3 个测试文件 29 条） | `_snapshots/v4-s4-preflight.zip`（3127.7 KB，sha256 `2c5eab66…7dd51f`） | `v4-s4-preflight` | 验收：**277 tests OK**（+29）；金标 rapid **8/8**、题干相似度 1.000；审计最近 3 批 30 张七项全 0；夹具自重 2.9 MB（10 张原图，为的是“拷出去就能回放”）→ 之后每拍快照约 3.1 MB |
| `v4-s4-preflight-b` | 2026-11-25 | 99 文件（**只补台账行**：自身 sha 只能写在自身之外，所以这一行的数字由 git 提交携带；代码与夹具同上行） | `_snapshots/v4-s4-preflight-b.zip`（3127.9 KB，sha256 `7cf06057…72a9fe`） | `v4-s4-preflight-b` | 验收：277 tests OK；金标 rapid 8/8；审计 30 张七项全 0；证据目录 `_snapshots/v4-s4-preflight/`（report.txt + t_close / gold_close / audit_close） |
| `v4-s4-session` | 2026-11-25 | 103 文件（S4.1：`core/device.py` + `core/session.py` + `test_device.py` / `test_session_fsm.py`，`tests/fakes.py` 加 `FakeClock`） | `_snapshots/v4-s4-session.zip`（3142.4 KB，sha256 `3b9225fd…c5f7a8d`） | `v4-s4-session` | 验收：304 tests OK；金标 rapid 8/8 相似度 1.000；审计 30 张七项全 0；FSM 10 轮 5 题点击 13 次全一致；真引擎冒烟 5/5（见 `_snapshots/v4-s4-session/`） |
| `v4-s4-session-b` | 2026-11-25 | 103 文件（**只补台账行与表格修正**：自己这一行的 sha 由 git 提交携带；代码同上行） | `_snapshots/v4-s4-session-b.zip`（3142.5 KB，sha256 `493fa076…831dbecd`） | `v4-s4-session-b` | 同上；另修掉 S3 尾部起把台账表拆成几十段的空行 |
| `v4-s4-vision` | 2026-11-26 | 105 文件（S4.2：新增 `core/vision.py` + `tests/test_vision.py`；`vision.py` 降为 189 行薄壳；`core/session.py` 切到 `self.vision`；`test_parse_page` / `test_ocr_roi` / `test_question_shot` / `test_session_fsm` 被测对象迁到 `core.vision`） | `_snapshots/v4-s4-vision.zip`（3148.1 KB，sha256 `9fa017a4…3f2dc9`） | `v4-s4-vision` | 验收：**315 tests OK**（+11）；金标 rapid 8/8、相似度 1.000（整页 OCR 1629–5418ms，未变慢）；审计 30 张七项全 0（见 `_snapshots/v4-s4-vision/`） |
| `v4-s4-vision-b` | 2026-11-26 | 105 文件（**只补台账行**：自己这一行的 sha 由 git 提交携带；代码同上行） | `_snapshots/v4-s4-vision-b.zip`（3148.2 KB，sha256 `1cc19054…aa967969`） | `v4-s4-vision-b` | 同上 |
| `v4-s4-aibridge` | 2026-11-26 | 107 文件（S4.3：新增 `core/aibridge.py` + `tests/test_aibridge_core.py`；`ai_bridge.py` 降为 71 行薄壳；`core/hooks.py` 加 `LogHooks`；`tests/fakes.py` 加 `FakeDesktop`；`vision.py` 改用共用适配器） | `_snapshots/v4-s4-aibridge.zip`（3155.6 KB，sha256 `f7143342…9a47b3e`） | `v4-s4-aibridge` | 验收：**336 tests OK**（+21）；金标 rapid 8/8、相似度 1.000；审计 30 张七项全 0；真引擎冒烟 17 行 / 取到答案 A（见 `_snapshots/v4-s4-aibridge/`） |
| `v4-s4-aibridge-b` | 2026-11-26 | 107 文件（**只补台账行**：自己这一行的 sha 由 git 提交携带；代码同上行） | `_snapshots/v4-s4-aibridge-b.zip`（3155.7 KB，sha256 `3b85d32a…db7fc59`） | `v4-s4-aibridge-b` | 同上 |
| `v4-s4-automation` | 2026-11-26 | 108 文件（S4.4：`core/session.py` 补长题滚动 / 判分下滚 / 提交轮询 / 导出 / 截图（353 → 701 行）；`core/aibridge.py` 加 `AiAnswerSource`；`core/vision.py` 加 `find_option`；`automation.py` 降为 107 行薄壳、`ocr_app` 切到 Session；`vision.py` / `ai_bridge.py` 清掉已搬走的实现；新增 `tests/test_session_flow.py`，`test_records` / `test_question_shot` / `test_option_warning` 重写） | `_snapshots/v4-s4-automation.zip`（3159.7 KB，sha256 `1a891702…f662c99`） | `v4-s4-automation` | 验收：**363 tests OK**（+27）；离线冒烟 39 项全过（15 帧 / 动作 18 次与夹具推算逐项一致、md 答案与金标全等、截图 q+判分各 5 张）；金标 rapid 8/8、相似度 1.000；审计 30 张七项全 0；证据 `_snapshots/v4-s4-automation/`（report + t/gold/audit/smoke 四份） |
| `v4-s4-automation-b` | 2026-11-26 | 108 文件（**只补台账行**：自己这一行的 sha 由 git 提交携带；代码同上行；临时冒烟脚本已删） | `_snapshots/v4-s4-automation-b.zip`（3159.9 KB，sha256 `7f5ad3c5…1f1d73bd8`） | `v4-s4-automation-b` | 同上 |
| `v4-s4-tk-adapter` | 2026-11-26 | 111 文件（S4.5：`core/app.py` 新建（`RunWorkspace` 三开关建目录 + q/无前缀/ai 存图 + `build_session` 显式组装）；`ocr_app_tk.py` 新建（`TkHooks` / `TkShell` / `build_app` / `run`，顶层不 import Tk）；`automation.py` 删除（107 行，`OCRApp` 基类 6 → 5）；`ocr_app` 删 `_run_dir`/`_shot_dir`/`_exporter` 与 20 行目录搭建、线程 target 改 `self._shell.run`；`ai_bridge` 的 `shot_saver` 改指 `workspace.ai_shot_saver(stats)` 并删 `_save_ai_page_shot`；`main.py` 6 → 10 只调 `ocr_app_tk.run()`；`sync_release` 清单 `automation.py` → `ocr_app_tk.py`；新增 `tests/test_app_core.py` / `tests/test_tk_shell.py`，`test_question_shot` 改测 `RunWorkspace`） | `_snapshots/v4-s4-tk-adapter.zip`（3166.3 KB，sha256 `87aa689a…a466d1b4`） | `v4-s4-tk-adapter` | 验收：**383 tests OK**（+20）；离线 Tk 冒烟 25 项全过（真窗口 0.18s、Session 与外壳共用 cfg/stop_event/adb_lock、001_ 落盘、主循环进出、on_close 正常）；S3 真机 5 题 27 类日志行 **27/27 有出处**（回放 68 行与真机 111 行的差额全部是 AI 侧/存图开关/提交打桩）；金标 rapid 8/8、相似度 1.000；审计 30 张七项全 0；证据 `_snapshots/v4-s4-tk-adapter/`（report + t/gold/audit/smoke/fields/replay/s3_log/newlines 九份） |
| `v4-s4-tk-adapter-b` | 2026-11-26 | 111 文件（**只补台账行**：自己这一行的 sha 由 git 提交携带；代码同上行；取证用临时脚本已删） | `_snapshots/v4-s4-tk-adapter-b.zip`（3166.6 KB，sha256 `716830cb…66c05fc8`） | `v4-s4-tk-adapter-b` | 同上 |
| `v4-s4-option-bottom` | 2026-11-26 | 112 文件（**S4.5 真机首轮暴露的解析缺陷**：无“查看提示”时选项区按 `option_zone_end_ratio=0.75` 截断，代码填空题的 A/B/C（屏高 81%~99%）被整段切掉、选项文本全空；修法是有竖带槽位时以最后槽位 + `row_tol_ratio` 放宽、仍空再退化为不截断；新增 `tests/test_option_bottom.py` 4 条；`docs` §9.1 补真机 10 题结果与两处错题定因） | `_snapshots/v4-s4-option-bottom.zip`（3169.3 KB，sha256 `54511654…cd077e18`） | `v4-s4-option-bottom` | 验收：真机 10 题 **8 对 2 错**（Q4 选项全空→已修；Q10 选项被 App 渲染吞成同一个 `List。`）→ 定因后修 Q4；**387 tests OK**（+4）；金标 rapid 8/8、相似度 1.000；审计最近 4 批 **50 张**（含本次 20 张）七项全 0；日志 27 类字段逐项对上、`q001..q010`/`001..010` 按新口径落盘、Q4 判分页下滚兜底真机首次生效；证据 `_snapshots/v4-s4-option-bottom/`（report + t/gold/audit/real_run/probe_before/probe_after/newlines + 两张现场图） |
| `v4-s4-option-bottom-b` | 2026-11-26 | 112 文件（**只补台账行**：自己这一行的 sha 由 git 提交携带；代码同上行；取证用临时脚本已删） | `_snapshots/v4-s4-option-bottom-b.zip`（3169.6 KB，sha256 `2d2d7fd7…3a8516ea`） | `v4-s4-option-bottom-b` | 同上 |
| `v4-s4-two-fixes` | 2026-11-26 | 113 文件（**S4.7 两个小改进**：`core/session.py` 的 `_note_option_texts` 改按去噪文本分组（部分重复也告警，空选项不参与）、新增 `_mark_edge_cuts` 并把 `ai_text` 送 answerer（导出/去重仍用干净 `question_text`）；`quiz_parser.py` 新增 `edge_cut_lines` + `_ascii_ratio` + `_tail_open` + `CODE_OPEN_TAIL_CHARS`/`CODE_PAIRS`；`layout_profile.py` 加 `code_edge_ratio=0.85` / `code_ascii_ratio=0.85`；新增 `tests/test_edge_cut.py` 6 条，`test_option_warning.py` +2） | `_snapshots/v4-s4-two-fixes.zip`（3175.1 KB，sha256 `b04daa5b…b0de6a3`） | `v4-s4-two-fixes` | 验收：真机第二轮 10 题 8 对 2 错（Q5 代码横裁、Q8 选项同名，均为题面残缺）→ 两处“日志没吭声”已补；**395 tests OK**（+8）；金标 rapid 8/8、相似度 1.000；审计最近 2 批 **40 张**七项全 0；20 张题图截断检测命中 2 张、其余 18 张 0 行且命中行 `in_q` 全 True；证据 `_snapshots/v4-s4-two-fixes/`（report + t/gold/audit/probe_cuts/probe_channel/newlines） |
| `v4-s4-two-fixes-b` | 2026-11-26 | 113 文件（**只补台账行**：自己这一行的 sha 由 git 提交携带；代码同上行；取证用临时脚本已删） | `_snapshots/v4-s4-two-fixes-b.zip`（3175.2 KB，sha256 `9e9563a0…7ffb87ad`） | `v4-s4-two-fixes-b` | 同上 |
| `v4-s5-qt-shell` | 2026-11-26 | 119 文件（S5.1：新增 `ui/__init__.py` / `ui/app.py` / `ui/settings.py` / `ui/qml/Main.qml`（QGuiApplication + `Main.qml` 空壳 + 窗口几何/置顶记忆）、`tests/test_ui_window_state.py` / `tests/test_qt_shell.py`；`main.py` 加 `--qt` 双入口（默认仍 Tk）；`config.py` 的 `SetProcessDPIAware` 在 Qt 模式下跳过；`tools/sync_release.py` 的 `SOURCE_DIRS` 加 `ui`、`SYNC_EXTS` 加 `.qml`；`requirements.txt` 加 `PySide6==6.8.3` 与 `requirements-full.txt` 四个包） | `_snapshots/v4-s5-qt-shell.zip`（3188.5 KB，sha256 `4bb9c1e2…28230a41d`） | `v4-s5-qt-shell` | 验收：**413 tests OK**（+18）；金标 rapid 8/8、相似度 1.000；审计最近 2 批 **40 张**七项全 0；QML 载入 0.99s（首启）/ 0.56s（二次），首启居中 → 关窗写 `ui_window=(370,116,1180,800)` → 二次启动回原位且 17 个旧键未丢；Tk 默认入口回归正常；证据 `_snapshots/v4-s5-qt-shell/`（report + t/gold/audit/qt_close/boot 两份日志/两张截图/newlines） |
| `v4-s5-qt-shell-b` | 2026-11-26 | 119 文件（**只补台账行**：自己这一行的 sha 由 git 提交携带；代码同上行；取证用临时脚本已删） | `_snapshots/v4-s5-qt-shell-b.zip`（3188.6 KB，sha256 `735b7797…0efc7a88`） | `v4-s5-qt-shell-b` | 同上 |
| `v4-s5-theme` | 2026-11-26 | 130 文件（S5.2：新增 `ui/theme.py` / `ui/qml/Theme.qml` / `ui/qml/qmldir` / `ui/qml/components/` 七个组件（Card/NavRail/PrimaryButton/ToggleRow/SlimSlider/StatusPill/LogPanel） / `tests/test_ui_theme.py`；`Main.qml` 52 → 253 行改成 NavRail + 组件预览页；`ui/app.py` 注入 `initialThemeKey` 并打主题日志；`tools/sync_release.py` 加 `SYNC_NAMES=("qmldir",)`；`tests/test_qt_shell.py` +6） | `_snapshots/v4-s5-theme.zip`（3205.4 KB，sha256 `b3bec6f6…a4020681`） | `v4-s5-theme` | 验收：**425 tests OK**（+12）；金标 rapid 8/8、相似度 1.000；审计最近 2 批 **40 张**七项全 0；4 套主题各一张真机截图（载入 1.27~1.34s）；首帧 **1.29s 热 / 1.58s 冷**，空 Window 基线就 0.70s，删 Controls 与换 RHI 后端均无收益 → 挂账；发布目录同步 12 个文件（含无后缀 `qmldir`）后 `--qt` 1.32s；Tk 默认入口回归正常；证据 `_snapshots/v4-s5-theme/`（report + t/gold/audit/boot/release_check/newlines + 四张主题图） |
| `v4-s5-theme-b` | 2026-11-26 | 130 文件（**只补台账行**：自己这一行的 sha 由 git 提交携带；代码同上行；取证用临时脚本已删） | `_snapshots/v4-s5-theme-b.zip`（3205.8 KB，sha256 `45bad958…fa63eb98`） | `v4-s5-theme-b` | 同上 |
| `v4-s5-theme-light` | 2026-11-26 | 130 文件（S5.2b：**追加第 5 套 `light` 浅色主题**——`Theme.qml` 4 套→5 套，ok/warn/error 改为「浅色在 palette 里覆盖、深色四套走常量兜底」；`ui/theme.py` 的 `THEME_ORDER` 5 项 + 新增 `tk_keys()`；`Main.qml` 色点改双层（外圈底色 + 内圈强调色）；`PrimaryButton` 禁用态文字改 muted、去掉 0.55 透明；`tests/test_ui_theme.py` 断言口径改「前 4 是 Tk 那 4 个」+ light 为 Qt 独有；`tests/test_qt_shell.py` 新增浅色调色板一条；`docs` §4 补 5.2b、§9.2 补一句） | `_snapshots/v4-s5-theme-light.zip`（3209.1 KB，sha256 `8275e674…d519f1`） | `v4-s5-theme-light` | 验收：**427 tests OK**（+2）；金标 rapid 8/8、相似度 1.000；审计最近 3 批 **50 张**七项全 0；五套主题真机图各一张并逐张取像素复核（bg/card 与 palette 逐项一致）；release 同步 4 文件后 `--qt` 1.68s、Tk 预热 0.5s；Tk 遇 `light` 回落 taupe 不崩；证据 `_snapshots/v4-s5-theme-light/` |
| `v4-s5-theme-light-b` | 2026-11-26 | 130 文件（**只补台账行**：自己这一行的 sha 由此后一个 git 提交携带，本行所在的 zip 无法自含自身 sha；代码同上行；取证脚本已删） | `_snapshots/v4-s5-theme-light-b.zip`（大小与 sha256 见 git 提交） | `v4-s5-theme-light-b` | 同上 |
| `v4-s5-theme-light-default` | 2026-11-26 | 130 文件（S5.2c：**默认翻到浅色 + 色点重排**——`ui/theme.py` 的 `THEME_ORDER` 改 `light` 首位、`ink` 次位，新增 `TK_KEYS` 常量、`DEFAULT_THEME="light"`；`Theme.qml` 的 keys / current 初值 / setKey 回落同步；`params.json` 的 `ui_theme` 写 `light`；`ocr_app` 引入 `_ui_theme_param`（请求键，落盘用）与 `_ui_theme`（生效键，必在 THEMES 里）分离，`ui_panels._switch_theme` 同步两者；`tests/test_ui_theme.py` 改断言口径 + 新增 3 条、`tests/test_qt_shell.py` 新增 QML 初值一条；`docs` §4 补 5.2c、§9.2 补一句） | `_snapshots/v4-s5-theme-light-default.zip`（3212.1 KB，sha256 `a8338569…cbff4d68`） | `v4-s5-theme-light-default` | 验收：**431 tests OK**（+4）；金标 rapid 8/8、相似度 1.000；审计最近 3 批 **50 张**七项全 0；默认首屏实拍浅色（`themeName` MAA 浅色 / 窗口色 `#f4f4f6`），5 个色点逐点取像素复核 `light → ink → taupe → graphite → green` 两图一致；Tk 开一次落盘仍 `light`（请求 `light` / 生效 `taupe`）、点色点切 green 落盘同步；release 同步 5 文件后 `--qt` 1.67s、Tk 预热 0.83s；证据 `_snapshots/v4-s5-theme-light-default/`（report + t/gold/audit/release_check/theme_pixels/tk_probe/newlines + 四张图） |
| `v4-s5-theme-light-default-b` | 2026-11-26 | 130 文件（**只补台账行**：自己这一行的 sha 由此后一个 git 提交携带，本行所在的 zip 无法自含自身 sha；代码同上行；取证脚本已删） | `_snapshots/v4-s5-theme-light-default-b.zip`（大小与 sha256 见 git 提交） | `v4-s5-theme-light-default-b` | 同上 |
| `v4-s5-preview-canvas` | 2026-11-26 | 133 文件（S5.3：**预览画布**——`core/overlay.py` 140→200 行，抽出 8 个几何纯函数（`line_widths` / `band_box` / `ocr_polylines` / `slot_rows` / `slot_label_pos` / `click_marker` / `label_layout` / `dashed_segments`）供 PIL 与 QPainter 共用；新增 `ui/preview_item.py`（numpy→QImage 不转 PIL、`QQuickPaintedItem` 直画叠加层、`frameReady` 走 QueuedConnection）与 `ui/preview_source.py`（后台 5fps 抓帧、连续 3 次失败退出）；`ui/app.py` 模块级 `qmlRegisterType` + `_start_preview`；`Main.qml` 重写为 NavRail + 左组件页 + 右 272px 竖屏预览栏；新增 `tests/test_preview_item.py` 24 条；`docs` §4 补 5.3） | `_snapshots/v4-s5-preview-canvas.zip`（3228.2 KB，sha256 `937805d0…29f189`） | `v4-s5-preview-canvas` | 验收：**455 tests OK**（+24）；金标 rapid 8/8、相似度 1.000；审计最近 3 批 **50 张**七项全 0；真机窗口实拍右侧预览出现真机判分页（`frameSize` 1080x2310 与参考帧一致、268x600 唯一色 5978、MAE 7.2）；性能 numpy→QImage 3.37ms + 画到 272x604 5.30ms = 8.67ms（三次 8.03/8.67/9.88）vs 30fps 预算 33.3ms → PASS；两路径 IoU 合成整数坐标 ocr **1.0000**、真实页 ocr 0.8870 / click 0.8091（band/slot 是 2px 虚线，错一格就掉一半，不计）；release 同步 5 文件后 `--qt` 首跑 11.05s（QML 缓存冷）/ 复测 1.26~1.99s、预览连接 1.87~2.61s，Tk 0.56~0.61s；证据 `_snapshots/v4-s5-preview-canvas/`（report + t/gold/audit/parity/release_check/newlines + 真机图两张 + 对照图六张） |
| `v4-s5-preview-canvas-b` | 2026-11-26 | 133 文件（**只补台账行**：自己这一行的 sha 由此后一个 git 提交携带，本行所在的 zip 无法自含自身 sha；代码同上行；取证脚本已删） | `_snapshots/v4-s5-preview-canvas-b.zip`（大小与 sha256 见 git 提交） | `v4-s5-preview-canvas-b` | 同上 |
| `v4-s5-four-pages` | 2026-11-26 | 142 文件（S5.4：**四页**——新增 `ui/params_model.py` / `ui/log_model.py` / `ui/device_model.py` / `ui/qml/pages/{DevicePage,QuizPage,LogPage,SettingsPage}.qml`、`tests/test_qt_models.py`、`tests/test_qt_pages.py`；`Main.qml` 改成 NavRail + `Loader` 懒加载 + 常驻 272px 预览栏并删掉组件预览页；`ui/app.py` 新增 `bind_models()`、`_apply_state` 补置顶重建的标题栏 hint 与几何回补、`_follow_device` 改走 `switch()`；`ui/preview_source.py` 新增 `switch()`（换设备不再在 GUI 线程 join）并顺带修 `start()` 的重启判断；`tests/test_qt_shell.py` +3、`tests/test_preview_item.py` +2；`docs` §4 补 5.4） | `_snapshots/v4-s5-four-pages.zip`（3261.4 KB，sha256 `791f0866…2a5eb0`） | `v4-s5-four-pages` | 验收：**490 tests OK**（+35）；金标 rapid 8/8、相似度 1.000；审计最近 3 批 **50 张**七项全 0；首屏只编译设备页、QML 载入 1.16~1.21s；四页真机实拍（设备页列出 `PCT_AL10 / 46HDU19821003257` 与 6 个开关按 params 勾 4 个 + 预览 1080x2310；答题页 prompt 同源、按钮禁用；日志页 `LogPanel` 铺满 788；设置页 5 滑条 / 5 开关 / 5 色点完整）；修掉用户报的两个真缺陷：置顶重建丢标题栏（修前 `0x-69FC0000` 四按钮全 0 → 修后 `0x-69310000`，运行中连切三次样式/几何/置顶位都对）、点「连接」时 GUI 线程 join 预览线程（外部 300ms 量法 2/60 → 进程内 100ms 打点 283 次 tick、最大 125ms、>300ms 0 次），scrcpy 参数 `--stay-awake --turn-screen-off --max-fps 60 --video-bit-rate 16M`；退出落盘 `ui_window=(370,116,1180,800)`、18 键齐全；证据 `_snapshots/v4-s5-four-pages/`（report + t/gold/audit/qt_boot/style_topmost_on/topmost_live/connect_ui/newlines + 四页实拍五张） |
| `v4-s5-four-pages-b` | 2026-11-26 | 142 文件（**只补台账行**：自己这一行的 sha 由此后一个 git 提交携带，本行所在的 zip 无法自含自身 sha；代码同上行；取证脚本已删） | `_snapshots/v4-s5-four-pages-b.zip`（大小与 sha256 见 git 提交） | `v4-s5-four-pages-b` | 同上 |
| `v4-s5-selector` | 2026-11-27 | 147 文件（S5.5a：**框选器 + 自动化接线**——新增 `ui/qml/CaptureOverlay.qml`（全屏无边框置顶 `Window` + 橡皮筋 + 取点模式 + Esc 取消）/ `ui/capture.py`（`CaptureController`：逻辑像素 × `devicePixelRatio`、反向拖拽归一、跨度 <8 按取消、迟到提交丢弃）/ `ui/automation_model.py`（`AutomationModel` + `AutomationHooks`：标定队列、四项启动前置检查、`finally` 复位 `running`、注入 `runner`/`ready` 可测）/ `tests/test_capture.py` / `tests/test_automation.py`；`ui/qml/pages/QuizPage.qml` 重写（运行控制卡 + 标定卡 + prompt 卡，两个运行按钮通电）；`Main.qml` 加 Esc `Shortcut` 与覆盖层实例；`ui/app.py` 注入 `capture`/`automation` + `LogRelay` 跨线程转发 + OCR 后台预热 + 全局 Esc 钩子 + `aboutToQuit` 收尾；`ui/device_model.py` 加 `service()`；`tests/test_qt_pages.py` 3 条替换 1 条；`docs` §4 补 5.5a、§9.2 拆 S5.5a/b） | `_snapshots/v4-s5-selector.zip`（3281.9 KB，sha256 `a66def93…d26c66c2`） | `v4-s5-selector` | 验收：**511 tests OK**（+21）；金标 rapid 8/8、相似度 1.000；审计最近 3 批 **50 张**七项全 0；真机鼠标 (300,300)→(900,800) 得 `_roi=(300,300,900,800)`，40% 黑遮罩 + 红虚框（600 × 500）+ 绿提示条可见；标定 `(200,200,900,700)`/`(400,500)`/`(500,600)` → `calibrated=True`；无设备时 `start()` 只记日志 `running=False`；**`adb devices` 为空，任务级验收与冷启留到 S5.5b**；证据 `_snapshots/v4-s5-selector/`（report + t/gold/audit/newlines + 七张截图） |
| `v4-s5-selector-b` | 2026-11-27 | 147 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；取证脚本已删） | `_snapshots/v4-s5-selector-b.zip`（3281.9 KB，sha256 `517da35c…0c439333`） | `v4-s5-selector-b` | 同上 |
| `v4-s5-tk-removed` | 2026-11-27 | 136 文件（S5.5b：**切默认入口**——删 9 个 Tk 模块（`ocr_app` / `ocr_app_tk` / `ui_panels` / `ui_widgets` / `gui_selectors` / `calibration` / `device` / `vision` / `ai_bridge`）+ 2 个测试（`test_tk_shell` / `test_ai_bridge`）；`main.py` 30 行只走 `ui.app.run`（`--qt` 仅兼容）；`config.py` 去 `SetProcessDPIAware`；`ui/theme.py` 去 `TK_KEYS`/`tk_keys()`；`ui/app.py` 去 `CLEANHELPER_QT_SHELL` 并给首帧日志补 `flush`；`tools/backfill_answers.py` 改走 `core.vision.Vision`；`tools/sync_release.py` 白名单收 11 项；另清 11 处"Tk 还在"的过时注释；`docs` §4 补 5.5b、§9.2 勾掉 S5.5b） | `_snapshots/v4-s5-tk-removed.zip`（3243.7 KB，sha256 `5ec725d6…8325a98d`） | `v4-s5-tk-removed` | 验收：**497 tests OK**（511−14）；金标 rapid 8/8、相似度 1.000；审计最近 3 批 **50 张**七项全 0；`import` 级残留 0 条；冷启首帧 **1.70s**（QML 载入 1.22s）/ 热 **1.25s**（0.73s）、`--qt` 兼容 1.29s（上一轮 1.58s / 1.29s）；真机 `connected=True` `1080x2310 密度 480`、预览出帧、设备页与答题页实拍正常；证据 `_snapshots/v4-s5-tk-removed/`（report + t/gold/audit/residue/boot ×3/newlines + 五张图） |
| `v4-s5-tk-removed-b` | 2026-11-27 | 136 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；取证脚本已删） | `_snapshots/v4-s5-tk-removed-b.zip`（3243.7 KB，sha256 `54b9f4a3…71f78cff`） | `v4-s5-tk-removed-b` | 同上 |
| `v4-s6-answer-rules` | 2026-11-27 | 144 文件（S6a：**纯逻辑层**——新增 `core/answer/`（`extract` 四层提取 + `sites` 8 站适配器 + `wait` 稳定判定）、三个测试与语料 27 条；不改运行期行为，S6b 才接 WebEngine） | `_snapshots/v4-s6-answer-rules.zip`（3264.6 KB，sha256 `537dfb9d…5b3a0a54`） | `v4-s6-answer-rules` | 验收：**554 tests OK**（497+57）；语料 **27/27 = 1.000**（要求 ≥95%，负例 6 条全未猜出）；等待模拟 2s→2.70s / 5s→5.70s / 9s→9.60s / 18s→18.60s；证据 `_snapshots/v4-s6-answer-rules/`（report + full/stats/newlines/verify_docs） |
| `v4-s6-answer-rules-b` | 2026-11-27 | 144 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；取证脚本已删） | `_snapshots/v4-s6-answer-rules-b.zip`（3264.7 KB，sha256 `fa97cae4…f37a43f2`） | `v4-s6-answer-rules-b` | 同上 |
| `v4-s6b-browser-shell` | 2026-11-27 | 151 文件（S6b-1：**内置浏览器外壳**——新增 `ui/qml/pages/BrowserPage.qml` 281 行（站点 chips + `WebEngineProfile` + JS 属性通道 + 隐藏遮罩）/ `ui/browser.py` 358 行（站点、跨线程 call、hidden、detach、profile 路径）/ `core/answer/pagejs.py` 178 行（probe / read / send 三类脚本拼接）/ `tests/test_pagejs.py` / `tests/test_browser.py` / `tests/test_browser_page.py` / `tests/browser_page_child.py`；`Main.qml` 加第五页 AI 网页与常驻 `browserLoader`（切页不销毁）；`ui/app.py` 在 `QGuiApplication` 之前初始化 WebEngine 并注入 `Browser` 与两条 profile 路径；`params.json` 加 `ai_site` / `browser_hidden_during_run`；**不接线 AutomationModel**，真机 5 题留 S6b-2） | `_snapshots/v4-s6b-browser-shell.zip`（3289.8 KB，sha256 `6a66d3cc…1c0ca4d1`） | `v4-s6b-browser-shell` | 验收：**600 tests OK**（554+46）；离线端到端 1 test / 2.627s、10 项 checks 全 true（compile 1221ms / loaded 1217ms / total 1225ms）；真机冒烟 `pass=true`、`same_object=true`（打 `evalTag=424242` 记号切页再切回仍在）、`warnings=[]`、点开 AI 页到 Kimi 首页渲染完 4.5s、切回 0.81s、profile 落 `%LOCALAPPDATA%\CleanHelper\webprofile`（端到端生成 34 文件含 Cookies）；真实入口 `ui.app.run()` exit 0 / QML 载入 1.23s；WebEngine import 156.8ms + initialize 0.0ms；证据 `_snapshots/v4-s6b-browser-shell/`（report + tests/e2e/gui/run/newlines + 两张实拍） |
| `v4-s6b-browser-shell-b` | 2026-11-27 | 151 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；取证脚本已删） | `_snapshots/v4-s6b-browser-shell-b.zip`（3291.0 KB，sha256 `02e7e016…e90e69ab`） | `v4-s6b-browser-shell-b` | 同上 |
| `v4-s6b2-answer-wiring` | 2026-11-27 | 153 文件（S6b-2：**内置浏览器接到答题流程**——新增 `core/answer/source.py`（`BrowserAnswerSource`）与 `tests/test_answer_source.py`；`params.ai_mode` ∈ {`browser`（默认）, `window`} 与 `browser_hidden_during_run` 两条受管键；`AutomationModel` 双模式（browser 不要求标定、不截图、不走 OCR）+ 运行期隐藏与结束恢复；设置页「AI 答案来源」卡、答题页按模式切换；`pagejs.input_text_js` + `send_text` 发送后回读输入框（`NO_SEND`）；`source.py` 加 `SETTLE_S=0.9` 静默窗与占位词判定、`_wait_started` 改判据；`params.json` 默认 `browser`） | `_snapshots/v4-s6b2-answer-wiring.zip`（3309.3 KB，sha256 `f1068b79…92cf2cb6`） | `v4-s6b2-answer-wiring` | 验收：**646 tests OK**（600+46）；金标 rapid 8/8、相似度 1.000；真机**文心一言连问 5 题 5/5**（A/B/C/D/ABD，3.2~5.5s，含多选）、`start()`→`hidden=True`→`stop()`→`hidden=False` 通过；8 站登录态盘点仅文心一言已登录；未登录站点单题 1.4s 收敛（修前 48.3s/题）；证据 `_snapshots/v4-s6b2-answer-wiring/`（report + t_full/gold/newlines/sites/smoke + 5 份探针日志 + 两份脚本） |
| `v4-s6b2-answer-wiring-b` | 2026-11-27 | 153 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；取证脚本已删） | `_snapshots/v4-s6b2-answer-wiring-b.zip`（3309.4 KB，sha256 `536fd40a…de1cbf29`） | `v4-s6b2-answer-wiring-b` | 同上 |
| `v4-doubao-send-fix` | 2026-11-27 | 153 文件（S6b-3：**豆包发不出题 / 读不到回复 / 卡住不能停**——`core/answer/pagejs.py` 拆出 `_fill_body()` + `fill_js()` + `press_js()`（灌字与点发送分两次 JS）、`_click_helper()` 提供 `__inner`/`__fire`、`send_js` 降级为探针兜底；`ui/browser.py` 的 `send_text` 改四步循环（等输入框 → 空一拍 → 等发送键 → 复核后重来，`SEND_ROUNDS=3`）+ 新增 `_call_until()`；`core/answer/sites.py` 豆包发键首选 `button[data-chat-action='send']`、assistant 改 `[class*='receive'] > div > div:first-child`；`ui/automation_model.py` 新增 `_fatal_stop()` 并给 `BrowserAnswerSource` 传 `should_stop`/`fatal`；测试 +17） | `_snapshots/v4-doubao-send-fix.zip`（3315.4 KB，sha256 `aec644f9…234e976d`） | `v4-doubao-send-fix` | 验收：**663 tests OK**（646+17）；金标 rapid 8/8、相似度 1.000；真机豆包连问 **5 题 5/5**（A/B/C/D/ABD，9.7 / 5.0 / 4.9 / 4.5 / 5.2s，每题等待 1.4~1.5s 判稳定）、叫停 → 返回 **0.1s**（单跑 0.0s）；修掉用户报的两个真缺陷：发送键命中外层包装且灌字同帧（改为两步 + 复核重来，真机取证 probe4 证伪合成指针五连——17 字纹丝不动 vs 原生 click 17→1 字）、发不出去不停机（`fatal` 回调立刻置停止位，终结“卡住”观感）；回复选择器改为 `[class*='receive'] > div > div:first-child`（修前命中含 `--conversation-message-content-padding-right` 的空布局）；行尾非快照问题 0 处；证据 `_snapshots/v4-doubao-send-fix/`（report + t_full/gold/newlines/doubao_smoke5/doubao_stop + send_probe4~8 的 txt 与 py） |
| `v4-doubao-send-fix-b` | 2026-11-27 | 153 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；取证脚本已删） | `_snapshots/v4-doubao-send-fix-b.zip`（3315.9 KB，sha256 `10b0d832…f285dcf`） | `v4-doubao-send-fix-b` | 同上 |
| `v4-code-block-copy` | 2026-11-27 | 155 文件（S6b-4：**题干带代码块的题**——新增 `core/codeblock.py`（`find_copy_buttons` 整行白名单 + 中心 x ≥ 0.55 屏宽、`compose` 题干 + `CODE_NOTE` + 原文并清 `EDGE_CUT_TIP/NOTE`、`read_clipboard`/`write_clipboard` + `SENTINEL` 哨兵）；`core/session.py` 加 `clipboard`/`clipboard_write` 注入与 `_grab_code_blocks` / `_mark_clipboard` / `_read_clipboard` / `_wait_clipboard`；`quiz_parser.py` 修两处丢字（`WATERMARK_RE` 的 `\b\d{5,}\b` 把含 11000/10500/12000/10000 的选项正文整行当水印、`_append_text` 的头部重复判定吃掉折行尾数 `00`）+ 新增 `_attribute_rows` 把“竖带槽位”与“前缀拟合”两条归属路径收成一份；测试 +23） | `_snapshots/v4-code-block-copy.zip`（3325.6 KB，sha256 `76789b25…c92755`） | `v4-code-block-copy` | 验收：**686 tests OK**（663+23）；金标 paddle 8/8、相似度 1.000；真机那张 SQL 题选项从 `A:'00' B:'' C:'9000,9500' D:''` 恢复成四段完整文本，点题目代码块右上角「复制」**0.11s** 从电脑剪贴板取回 `SELECT * FROM employees WHERE salary > 10000;`；拼好的题面真的发给豆包 **两次都答 B**（发送 6.6 / 9.8s，等待各 1.5s 判稳定）；证据 `_snapshots/v4-code-block-copy/`（report + copy_probe/parse_probe/code_probe2/doubao_code 的 py 与 txt + code_ai_text/code_case.json/now.png） |
| `v4-code-block-copy-b` | 2026-11-27 | 155 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；取证脚本已删） | `_snapshots/v4-code-block-copy-b.zip`（3326.3 KB，sha256 `960ee6cb…2aab0529`） | `v4-code-block-copy-b` | 同上 |
| `v4-s6b5-batch-regress` | 2026-11-27 | 155 文件（S6b-5：**browser 模式整组真机回归**——取证脚本 `_build/batch_regress.py`（不进快照；产品路径 QML → 连接 → `build_session` → `Session.run()`，段 A 连跑 N 题 + 段 B 启动 5s 叫停，`TapDevice` 记点击）；`quiz_parser._attribute_rows` 改**区间归属**（末项另用一整倍行距挡页脚）；`core/answer/pagejs.py` 的 `probe_js` 返回加 `count` + `parse_probe` 解析；`core/answer/wait.Probe` 加 `count` 字段；`core/answer/source.py` 的 `_FreshProbe`/`_wait_started` 认条数、`_ensure_idle` 交出发送前最后一帧当基线；`ui/browser.py` 透传 `count`；测试 +4（`test_parse_option_recovery.MultiRowOptionTest` 2 条、`test_answer_source.SameAnswerTwiceTest` 2 条）+ `test_pagejs` 补 2 条与 count 口径） | `_snapshots/v4-s6b5-batch-regress.zip`（3331.8 KB，sha256 `92cfff80…6792577e`） | `v4-s6b5-batch-regress` | 验收：**692 tests OK**（688+4）；金标 rapid **8/8**、相似度 1.000；审计最近 3 批 **14 张**七项全 0；真机整组 **6/6**（A/A/D/A/B/A，含相邻同答案与两次代码块「复制」）、叫停 **0.2s**、导出 md 6 题 / xlsx 7 行 × 6 列与统计一致；三处真缺陷：折行选项归属（区间规则）、相邻同答案被判“没回复”（改用消息条数）均为真机先暴露再修在根上 |
| `v4-s6b5-batch-regress-b` | 2026-11-27 | 155 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；取证脚本留在 `_build` 不进快照） | `_snapshots/v4-s6b5-batch-regress-b.zip`（3331.9 KB，sha256 `0cee6dfd…93c1328a`） | `v4-s6b5-batch-regress-b` | 同上 |
| `v4-s6b6-console-preview` | 2026-11-27 | 158 文件（S6b-6：**日志与终端同口径、预览不再悄悄停摆、点连接不再多出窗口**——新增 `ui/console.py`（`prepare_console` 切 65001 + 两个流 UTF-8、`Tee` 按行镜像日志页、`redirect_fd(2)` + `_pump_native` 拦 Chromium 写原生 fd 2 的 `js:`，preload 噪音两边都不写）+ `tests/test_console.py`；`main.py` 加 `_prepare_console()`；`ui/app.py` 在 QML 载入前 `console.install(models.logs)`；`ui/preview_source.py` 把“连续失败到上限就退线程”改成**退避重试**（`RETRY_BACKOFF_S=2.0`、同一条状态只报一次、设备后插上自动出帧）；`ui/device_model.py` 在勾了 `--turn-screen-off` 时明说预览会停在关屏前最后一帧；`adb_service.py` 新增 `scrcpy_running()` / `scrcpy_sessions()`（设备端 `@scrcpy_<scid>`）并把 `launch_scrcpy` 改成**跨进程去重**（返回可读状态）+ `tests/test_scrcpy_dedupe.py`） | `_snapshots/v4-s6b6-console-preview.zip`（3344.9 KB，sha256 `3f9fa4aa…fc909a8f`） | `v4-s6b6-console-preview` | 验收：**711 tests OK**（692+19）；真机 `_build/log_regression.py` 日志页出现 `[qt] 预览已连接`、噪音两条链路均 0 行、CSP 真告警保留；`_build/gui_latency_diag.py` GUI 心跳 996 次 / 20s（平均 20.0ms、p95 32ms、最大 63ms、>300ms 0 次），打开软件 `scrcpy.exe` **0→0**（预览只读截屏，不自动起镜像）；`_build/scrcpy_skip_check.py` 残留会话时 `1→1`（返回“跳过启动：…已有 1 个”）；设备端判据取证：3 个窗口 ↔ 3 个 scid、新起一个变 4、收掉回 3 |
| `v4-s6b6-console-preview-b` | 2026-11-27 | 158 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；取证脚本留在 `_build` 不进快照） | `_snapshots/v4-s6b6-console-preview-b.zip`（3345.6 KB，sha256 `305d8305…5ffcddbe`） | `v4-s6b6-console-preview-b` | 同上 |
| `v4-s6b6-screenoff-note` | 2026-11-27 | 158 文件（S6b-6b：**关屏结论更正**——`ui/device_model.py` 的连接日志从“右侧预览会停在关屏前的最后一帧”改成“手机屏会熄灭，右侧预览不受影响（仍按实时画面刷新）”，注释写明旧结论为何错（`keyevent 223` 会进 Asleep，与 scrcpy 的 `--turn-screen-off` 不等价）；`tests/test_qt_models.py` 新增 `test_screen_off_note_says_preview_still_works`；`docs` S6b-6 段两处标注被推翻 + 新增 S6b-6b 段；代码行为未变） | `_snapshots/v4-s6b6-screenoff-note.zip`（3347.1 KB，sha256 `e856d7bd…3f56e7a2`） | `v4-s6b6-screenoff-note` | 验收：**712 tests OK**（711+1）；真机对照 `_build/screen_off_live_check.py` vs `_build/scrcpy_screenoff_live.py`——`keyevent 223` 关屏：`mWakefulness=Asleep`、亮度 0.0、三帧 sha 全同；真 scrcpy（产品同款参数）关屏：`mWakefulness=Awake / mStayOn=true / state=ON`、亮度 146.9→246.6→246.6、三帧 sha 全不同（预览实时） |
| `v4-s6b6-screenoff-note-b` | 2026-11-27 | 158 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；两份真机取证脚本留在 `_build` 不进快照） | `_snapshots/v4-s6b6-screenoff-note-b.zip`（3347.5 KB，sha256 `9097d184…553aad7d`） | `v4-s6b6-screenoff-note-b` | 同上 |
| `v4-s7-supermode-rules` | 2026-11-30 | 160 文件（S7.1：**超能模式纯函数层**——新增 `core/supermode.py` 262 行（`fold`/`normalize` NFKC 归一、`find_text` 完全相等>前缀>包含且取最上、`Row`/`dashboard_rows` 按 y 邻近聚行 + 进度正则 + 最右动作按钮、`pick_pending` **默认要求带按钮**、`dhash`/`distance`/`is_stable` 64 位阈值 6）+ `tests/test_supermode.py` 23 条；不动 adb / Session / UI） | `_snapshots/v4-s7-supermode-rules.zip`（3356.2 KB，sha256 `5279dbcb…625425ef`） | `v4-s7-supermode-rules` | 验收：**735 tests OK**（712+23）；真机 `_build/supermode_live_check.py`（答题页 1080×2310、13 行 OCR）：`find_text` 10/10 命中、坐标误差 0px，加空格与全角空格写法均命中；`dhash` 同屏 0、异题 12、单帧 33ms；合成仪表盘聚 3 行并挑中 3/10；**真机逮到**答题页题号「1单选题 1/5」被当任务 → `pick_pending` 加 `require_action` 后复测“挑中的行：无” |
| `v4-s7-supermode-rules-b` | 2026-11-30 | 160 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；真机脚本 `_build/supermode_live_check.py` 留在 `_build` 不进快照） | `_snapshots/v4-s7-supermode-rules-b.zip`（3357.1 KB，sha256 `dbf4e424…4a1aa9a4c`） | `v4-s7-supermode-rules-b` | 同上 |
| `v4-s7-supermode-spine` | 2026-11-30 | 162 文件（S7.2：**执行链**——新增 `core/spine.py` 285 行（`parse_package`/`parse_activity` 解 `mCurrentFocus`、`launch_app` 有 Activity 走 `am start -n` 否则 `monkey`、`wait_stable` dHash 两帧、`wait_page` 再加一道 `looks_loading`、`tap_text`/`walk` 找不到下滚 2 屏再滚回原处、`go_home` 逐次判断包名与首页词）+ `tests/test_spine.py` 23 条；`core/supermode.py` 加 `LOADING_WORDS`/`looks_loading`（+16 行）与 `tests/test_supermode.py` +3 条；不碰 Session / UI） | `_snapshots/v4-s7-supermode-spine.zip`（3368.4 KB，sha256 `169e88c4…e9a923fb40`） | `v4-s7-supermode-spine` | 验收：**761 tests OK**（735+26）；真机 `_build/spine_probe.py` / `spine_live_check.py` / `spine_step2_live.py` / `spine_home_live.py`：前台包名 `com.jnbank.jnsg`、`monkey` 0.43s 回首页、首页 39~40 行；`walk(["学习强行"])` 8.09s 点 (413,1347)；`walk(["学习强行","信息技术部"])` 14.95s 点 (144,815) 落进部门页「信息技术部(6)」；滚一屏 dHash 距离 **20**（阈值 6，纠正上一段“滚不动”的误判）；**真机逮到**连按 3 次返回直接退到桌面 → `go_home` 复测只按 **1 次**就停在首页、前台仍是 App；`wait_page` 让同一页从 5 行「加载中...」等到 38 行 |
| `v4-s7-supermode-spine-b` | 2026-11-30 | 162 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；四个真机脚本 `_build/spine_*.py` 留在 `_build` 不进快照） | `_snapshots/v4-s7-supermode-spine-b.zip`（3369.0 KB，sha256 `06e084d4…7c7b0724c`） | `v4-s7-supermode-spine-b` | 同上 |
| `v4-s7-supermode-dashboard` | 2026-11-30 | 164 文件（S7.3：**仪表盘下钻与交接**——新增 `core/dashboard.py` 107 行（`Dashboard.open/read/pick/enter/choose`、`TASK_STEPS` 三步、点完报“已进入答题页”）+ `tests/test_dashboard.py` 24 条；`core/supermode.py` 加 `Card`/`cards`/`pick_lightest`/`quiz_page`/`METRIC_ROW_GAP` 护栏（+31 行）与 `CardsTest` 11 条 + `QuizPageTest` 4 条；`core/spine.py` 加 `open_app()`（启动后回首页，monkey 不重置页面）；不碰 Session / UI） | `_snapshots/v4-s7-supermode-dashboard.zip`（3379.3 KB，sha256 `29301bb2…e06fbe3f32`） | `v4-s7-supermode-dashboard` | 验收：**800 tests OK**（761+39）；真机 `_build/dashboard_probe.py` + `dashboard_live_check.py`：`open` 42.32s 三步点击 (413,1347)/(144,816)/(582,559)、「信息技术部」页 `wait_page` 等了 3 轮；`read` 三张卡全对（风险传导 20/22/110%、重点业务 50/65/130%、科技法规 50/84/168%）；`pick` 挑中「重点业务」；`enter` 4.44s 落在答题页并报 `已进入答题页：单选题 1/5`（题干+ABCD+查看提示）；`go_home` 从答题页按 3 次返回 18.37s；**真机逮到**「研发陪练」数值行被算进「科技法规」（表头护栏补上）、`monkey` 不重置页面致第 1 步失败 |
| `v4-s7-supermode-dashboard-b` | 2026-11-30 | 164 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；两个真机脚本 `_build/dashboard_probe.py` / `dashboard_live_check.py` 留在 `_build` 不进快照） | `_snapshots/v4-s7-supermode-dashboard-b.zip`（3379.8 KB，sha256 `ca969bba…d8df6b36533`） | `v4-s7-supermode-dashboard-b` | 同上 |
| `v4-s7-supermode-cdp` | 2026-11-30 | 166 文件（S7.4：**CDP 生产化**——新增 `core/cdp.py` 528 行（`port_for_pid` 9300+pid%200、`parse_sockets`/`latest_socket` **去掉 `@` 前缀**、`pick_page`、最小 WS 客户端 + `Cdp.open/close/quiz/nodes/evaluate`、断连自愈一次、`normalize_quiz` 擦题干 `[题目：]` 与选项重复字母、`read_quiz` 三条出口回退 OCR）+ `tests/test_cdp.py` 42 条；`tools/cdp_probe.py` 保留为诊断脚本；不碰 Session / UI） | `_snapshots/v4-s7-supermode-cdp.zip`（3394.8 KB，sha256 `8acb333a…a4ffc90e`） | `v4-s7-supermode-cdp` | 验收：**842 tests OK**（800+42）；真机 `_build/cdp_live_check.py`：`open` 0.27s（socket pid 12039 → `tcp:9339`）、`quiz()` 66ms 建链 / **8ms** 纯读取、判断题与单选题两轮题干+选项 px 全对、同屏 OCR 14 行且 `A．：A:3年` / `B.` / `D.D:10年` 分裂（正是 CDP 要解决的问题）、`close()` 后 `forward --list` 为空且重复 `close()` 0 行、回退演练 3.67s 拿回 15 行；**真机逮到** DOM 脏数据（题干带 `[题目：]`、选项 `raw` 是 `A.A:正确`）→ 补 `normalize_quiz` |
| `v4-s7-supermode-cdp-b` | 2026-11-30 | 166 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；真机脚本 `_build/cdp_live_check.py` 与结果 `cdp_live_check.json` 留在 `_build` 不进快照） | `_snapshots/v4-s7-supermode-cdp-b.zip`（3395.3 KB，sha256 `0c61009a…643856b4`） | `v4-s7-supermode-cdp-b` | 同上 |
| `v4-s7-supermode-ui` | 2026-11-30 | 166 文件（S7.5：**超能模式 UI**——`core/supermode.py` 加配置段（5 个受管键、`steps_to_text`/`split_steps`/`normalize_config`，空链回默认、截 8 步）+101 行；`core/dashboard.py` 的 `TASK_STEPS` 改用 `sm.DEFAULT_STEPS`；`ui/params_model.py` 加 `SUPERMODE_KEY`/`supermodeChanged`/6 属性/整段落盘（段非对象时记 `_invalid`）；`ui/automation_model.py` 加 `supermodeEnabled/Text/Hint` + 信号转发 + 启动日志；`ui/qml/pages/QuizPage.qml` 加「超能模式」卡（启用开关 / 步骤链 `TextField` + 恢复默认 / CDP 开关 / 只支持选择题提示）+118 行；`params.json` 加 `supermode` 段（`enabled=false`，保留 `expand_depth`/`max_refresh`）；测试 +27） | `_snapshots/v4-s7-supermode-ui.zip`（3405.3 KB，sha256 `abf9a623…22000ee8`） | `v4-s7-supermode-ui` | 验收：**869 tests OK**（842+27）；GUI 三张实拍（`_build/quiz_supermode_{off,on,on_ink}.png`，1180×800，QML 警告 0）：未启用橙提示 / 启用 `已启用：3 步 · CDP` / 深墨蓝可读；步骤链 `首页/学习强行、我的任务/返回` → `首页 → 学习强行 → 我的任务 → 返回`；**测试逮到** `steps: ""` 走字符串分支产出空链 → `_step_entries` 统一兜底默认三步 |
| `v4-s7-supermode-ui-b` | 2026-11-30 | 166 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；GUI 验收脚本 `_build/quiz_supermode_shot.py` 与三张截图留在 `_build` 不进快照） | `_snapshots/v4-s7-supermode-ui-b.zip`（3405.8 KB，sha256 `5abcf4f6…71409ff6`） | `v4-s7-supermode-ui-b` | 同上 |
| `v4-s7-supermode-flow` | 2026-12-01 | 169 文件（S7.6：**编排接进 Session**——新增 `core/flow.py` 160 行（`SupermodeFlow.open/next_quiz/refresh`、`max_refresh` 坏值回默认、`MAX_CARDS=12`、`_leave_quiz` 先看再按且点「退出」、`_pick` 排除刚离开的那张卡）+ `tests/test_flow.py` 24 条 + `tests/test_session_supermode.py` 10 条；`core/session.py` 注入 `flow`/`_pending`（第一轮复用编排交回的帧，省一次截图+OCR）、组结束换卡、认不出算一次重进、换卡后清 `answer_ctx`/`state`；`core/app.py` 加 `flow_factory`；`app_state.RunConfig` 加 `supermode` 整段快照；`ui/params_model.py` 加 `supermode_config()`（交副本）；`ui/automation_model.py` 建 `Spine` + flow；`core/supermode.py` 加 `DEFAULT_PACKAGE`；`docs` §4 补 S7.6 段、§9.2 补勾） | `_snapshots/v4-s7-supermode-flow.zip`（3419.4 KB，sha256 `80bc3afd…20f82503cc`） | `v4-s7-supermode-flow` | 验收：**909 tests OK**（869+40）；真机 `_build/flow_live_check.py`（1080×2310，**从桌面起跑**）：`open` 38.67s 点 4 次落 `单选题 1/5`、`next_quiz` 16.69s 换到「科技法规」、`refresh` 17.25s（预算 1/3，途中遇一次“还在加载中，再等一轮”）、`go_home` 19.24s 按 3 次返回停在首页；**真机逮到两条缺陷**——空 `package` 会去 monkey 启动桌面（改由 `sm.DEFAULT_PACKAGE` 兜底）、三张卡都「已练习 0 次」时 `next_quiz` 又点回同一张（`_pick` 排除刚离开的卡） |
| `v4-s7-supermode-flow-b` | 2026-12-01 | 169 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；真机验收脚本 `_build/flow_live_check.py` 与结果 `flow_live_check.txt` 留在 `_build` 不进快照） | `_snapshots/v4-s7-supermode-flow-b.zip`（3420.0 KB，sha256 `a93022de…f63864a47`） | `v4-s7-supermode-flow-b` | 同上 |
| `v4-s7-supermode-round` | 2026-12-01 | 169 文件（S7.7：**真机整轮**——`core/flow.py` 换卡改“先看再按”（`_turn` 开头先 `look()`、`_adopt_new_card()` 认“App 自己跳进的新卡”、`_leave_quiz` 之后再判一次）+ `tests/test_flow.py` 加组结束页夹具（`END_LINES` / `flow_pages_with_end` / `finish_group`）与 `test_adopts_the_card_the_app_jumped_to`；真机摸出“点「完成」后 App 自己跳下一张卡”这条缺陷；`docs` §4 补 S7.7 段、§9.2 补勾；真机整轮脚本 `_build/batch_regress.py --supermode` 与现场取证 `_build/where_live.py` 留在 `_build` 不进快照） | `_snapshots/v4-s7-supermode-round.zip`（3423.0 KB，sha256 `d2cdaa44…c931ed8c30`） | `v4-s7-supermode-round` | 验收：**910 tests OK**；真机整轮 `--questions 10 --supermode` 4m39s（09:41:56 → 09:46:35）：`open()` 从桌面起（学习强行 → 信息技术部 → 我的任务 → 重点业务）落 `单选题 1/5`，点「完成」后换卡 21s 进新卡（日志“App 已自己进了下一张卡”），`flow.cards=2`、`refreshes=0/3`、点击 34 次、判分 10 题（8 对 2 错）、导出 `screenshots/20261201_094207/`（md 3252 B + xlsx 6507 B） |
| `v4-s7-supermode-round-b` | 2026-12-01 | 169 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；真机整轮脚本 `_build/batch_regress.py --supermode`、现场取证 `_build/where_live.py` 与结果 `batch_regress_s77.txt` 留在 `_build` 不进快照） | `_snapshots/v4-s7-supermode-round-b.zip`（3423.5 KB，sha256 `2a1a8707…5d8e6bc4f8`） | `v4-s7-supermode-round-b` | 同上 |
| `v4-s7-cdp-quiz` | 2026-12-01 | 170 文件（S7.8：**CDP 取题接入**——`core/session.py` 加 `cdp` 注入、`_dom_question()`（`quiz()` 返回 → 题干 + `{字母: {"pos", "text"}}`，点击坐标直接用 DOM 里的 `px` 设备像素；字母只认 A~H）、`_read_dom_question()` 的四条回退 OCR 分支、`_close_cdp()`；`core/app.py` 在 `supermode.data_source == "cdp"` 时造 `core.cdp.Cdp`；`tests/test_session_cdp.py` 13 条 + `tests/test_app_core.py` +3 条；真机两轮在“没等到新回复”×3 处停机后**取证定案**并修两条：(1) `core/answer/source.py` 加 `GRACE_ROUNDS=1` 宽限（超时且仍挂着停止键就再跑一轮）+ 3 条测试；(2) `Probe` / `probe_js` / `parse_probe` / `ui/browser.py` 读 `data-message-id`，`_FreshProbe` 认新消息编号——豆包页面虚拟化、助手节点条数到 4 就不再涨，相邻两题答案相同时文本与条数双双不变；+2 条测试 +2 条解析测试；`docs` §4 补 S7.8 段、§9.2 补勾） | `_snapshots/v4-s7-cdp-quiz.zip`（3433.9 KB，sha256 `447115a8…edc01953`） | `v4-s7-cdp-quiz` | 验收：**933 tests OK**（926+7）；真机两轮各 **10/10** 判分、CDP 命中 10 / 回退 0、首题 297 / 281ms 其后 0~16ms（含一道 5 选项题）、点击 34 / 38 次、进卡 2 张、零「没等到新回复」；导出 `screenshots/20261201_104151/`（md 2699 B + xlsx 6655 B，答对 5/10）与 `screenshots/20261201_104751/`（md 3937 B + xlsx 7110 B，答对 7/10）；**真机逮到三条缺陷**——宽限在豆包上不触发（该页不渲染停止键）、相邻同答案被判“没回复”（改认 `data-message-id`）、助手节点条数触顶 4 |
| `v4-s7-cdp-quiz-b` | 2026-12-01 | 170 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；真机整轮脚本 `_build/batch_regress.py --data-source cdp`、现场取证 `_build/doubao_gap_diag.py` / `doubao_node_diag.py` 与结果 `batch_regress_s78{,c,d,e}.txt` 留在 `_build` 不进快照） | `_snapshots/v4-s7-cdp-quiz-b.zip`（3433.9 KB，sha256 `5e0a00d0…fe945ab1`） | `v4-s7-cdp-quiz-b` | 同上 |
| `v4-s8-reconnect` | 2026-12-01 | 173 文件（S8：**断线自愈**——新增 `core/reconnect.py` 150 行（`looks_offline` 认六种 adb 口吻、`Reconnector` 2s 轮询 / 15s `adb reconnect` / 超时放弃，时钟与等待全注入、`on_attempt` 进度回调）+ `tests/test_reconnect.py` 12 条 + `tests/test_session_reconnect.py` 13 条；`core/device.py` 加 `offline`（只认掉线，锁超时/解码失败不置位）；`adb_service.py` 加 `reconnect()`（先 `reconnect offline` 再按 serial 重连）；`core/session.py` 加 `reconnector` 注入与 `_handle_device_lost` / `_rebuild_channel` / `_note_reconnect` / `_wait_minutes`，超能模式两处空屏先判掉线；`config.py` 三常量、`app_state.RunConfig.reconnect_timeout_min`、`params.json` 同键；`ui/params_model.py` 加 `reconnectTimeout`、`ui/automation_model.py` 加两个状态文案与「正在重连 (n)」、`SettingsPage.qml` 加「断线自愈」卡；`tests/test_device.py` +4、`test_automation` +3、`test_qt_pages` 滑条 5→6；`docs` §4 补 S8 段、§9.2 补勾） | `_snapshots/v4-s8-reconnect.zip`（3452.5 KB，sha256 `c7f27543…ceaa5c08`） | `v4-s8-reconnect` | 验收：**966 tests OK**（933+33）；真机**规格那条验收手段失效**——`adb kill-server` 之后客户端自己拉起 daemon（`_build/adb_kill_probe.py` 8 轮全 `rc=0`、只是慢到 5.7s，stderr 只有 `* daemon started successfully`），两次整轮 6 题 0 行断线痕迹、无 `paused_offline`；改用 `adb usb` 重启设备端 adbd（`_build/adb_usb_probe.py` 3 轮：设备真的消失 0.5~0.75s、`error: closed` / `device 'XXX' not found`），`batch_regress.py` 加 `--bounce-usb` / `--bounce-for`；真机整轮 `--questions 6 --supermode --bounce-usb 90 --bounce-for 12` 3m21s：重启 adbd 19 次（15 次设备已不在）、三次掉线全被接住（`paused_offline → reconnecting` ×3，每轮等 4~5s 恢复后“重新截一屏继续当前题”）、判分 **6/6**、进卡 2 张、点击 22 次、导出 `screenshots/20261201_134755/`（md 1574 B + xlsx 6030 B） |
| `v4-s8-reconnect-b` | 2026-12-01 | 173 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；真机取证脚本 `_build/adb_kill_probe.py` / `_build/adb_usb_probe.py`、整轮脚本 `_build/batch_regress.py --bounce-usb` 与结果 `batch_s8_reconnect{,2,3}.txt` 留在 `_build` 不进快照） | `_snapshots/v4-s8-reconnect-b.zip`（3453.4 KB，sha256 `34376605…64e81c6`） | `v4-s8-reconnect-b` | 同上 |
| `v4-s11-subject-queue` | 2026-12-02 | 178 文件（S11：**按清单排队刷科目 / 预算不再被重进重置**——新增 `core/subjects.py`（`Rule` + `parse_rules`：`[重点业务][科技法规][研发陪练](LINUX|JAVA|SQL)`，方括号顶级科目、紧跟圆括号只认那几个子科目、不写括号=整类、留空=不筛选；`norm()` NFKC 折叠）+ `tests/test_subjects.py`；`core/flow.py` 加清单排队（`_choose` 按清单顺序、`_canonical` 把子科目归到清单写的大类，OCR 切碎的大类名不会再触发预算重算）、`budget` 进科目时冻结、`token` 只在换科目时 +1、`MAX_CARDS` 12→200（只当安全阀）；`core/session.py` 上限按 `(auto, flow.token)` 双基线判，够数先 `_supermode_next_subject()` 回列表换下一个未达标科目（手动上限优先时收工）；`core/supermode.py` 认 `0./60题` / `SQL:` / 并成一框的「已练习完成率」，纯标题行须被下一行汇总表头确认（页面标题「我的任务」不再当大类名）；`core/dashboard.py` 加 `locate()`（边翻边认、找不到滚回原位、`MAX_SCREENS=4`）+ `read(lines, group)` 跨屏继承大类名；`ui/params_model.py` 加 `supermodeSubjects` / `supermodeSubjectsDefault`、`QuizPage.qml` 加「刷题科目」卡、`params.json` 加 `supermode.subjects`；`tests/test_audit_screens.py` 素材依赖用例改整类跳过；测试 +58） | `_snapshots/v4-s11-subject-queue.zip`（3495.1 KB，sha256 `8451d0ae…cfb5b9`） | `v4-s11-subject-queue` | 验收：**1061 tests OK**（1003+58；仓内镜像 1057 OK + 1 类跳过）；真机只读 `_build/s11_live/_verify_cards.py --locate`（46HDU19821003257 / PCT_AL10，1080×2310）：顶屏 3 卡读对（风险传导 20/20、重点业务 **50/54**、科技法规 **50/92 184.0%**），两张已达标跳过 → 下翻一屏 6 个子科目全带 `研发陪练/` → 挑中 `研发陪练/LINUX`、预算 **66**（60 题上浮 10%）；59 题的根因是「每答完一组回列表重进同一张卡 → 上限基线被重置 → 靠旧 `MAX_CARDS=12` 拦下」，已冻结预算修在根上 |
| `v4-s11-subject-queue-b` | 2026-12-02 | 178 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；真机只读自检 `_build/s11_live/_verify_cards.py` 与结果 `_verify_cards.txt`、临时比对/打补丁脚本 `_build/_diff_repo.py` / `_diff_detail.py` / `_patch_plan.py` / `_mirror_repo.py` / `_fix_row.py` 留在 `_build` 不进快照） | `_snapshots/v4-s11-subject-queue-b.zip`（3497.3 KB，sha256 `301aabb6…34e51a45`） | `v4-s11-subject-queue-b` | 同上 |
| `v4-s12-answer-miss-skip` | 2026-12-02 | 178 文件（S12：**一道题读不到答案不再拖停整轮**——`core/session.py` 的 `_note_answer_miss()` 到 `AI_ANSWER_MAX_MISS=3` 只报告，收不收工交给新加的 `_supermode_skip_subject()`（超能自动上限 → `flow.skip_subject()` 回列表重评换科目；手动上限/经典流程照旧停机），`_handle_question()` 的读不到答案分支与 `_supermode_turn(..., skip=True)` 接线；`core/flow.py` 把 `_finish_current` 拆成 `_drop_current(note)`（“够数”与“卡题”共用：跳过的科目同样记进 `spent`，否则回去还是同一道读不懂的题）、新增 `skip_subject()` 与 `_restart_queue()`（按返回 →「退出」弹窗 → 回「我的任务」→ 重新读卡重新评估 → 进下一个没刷够的科目）、`skipped` 列表进收尾日志「卡题跳过：X」；测试 +6：`test_flow.SkipSubjectTest` 3 条 + `test_session_supermode.AnswerMissSkipTest` 3 条，`test_session_flow.AnswerMissTest` 改为“只报告不停机”） | `_snapshots/v4-s12-answer-miss-skip.zip`（3499.4 KB，sha256 `491eb6f3…0c9595`） | `v4-s12-answer-miss-skip` | 验收：**1067 tests OK**（1061+6；仓内镜像 1063 OK + 1 类跳过）；真机 `_build/s12_live/_verify_skip.py`（46HDU19821003257）：进 `研发陪练/LINUX`（预算 8）→ 跳过 → 回列表重评（重点业务 50/54、科技法规 50/92 已达标自动略过）→ 进 `研发陪练/JAVA`（token 2、预算 66），`spent` / `skipped` 均含 LINUX |
| `v4-s12-answer-miss-skip-b` | 2026-12-02 | 178 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；真机自检 `_build/s12_live/_verify_skip.py` 与结果 `_verify_skip.txt`、临时脚本 `_build/_diff_repo.py` / `_mirror_repo.py` 留在 `_build` 不进快照。另注：`params.json` 是 `.gitignore:15` 忽略的运行时文件，本机那份被旧版 GUI 落盘写丢了 `supermode.subjects`，`normalize_config` 缺省补默认清单、下次落盘自动写回，不影响行为） | `_snapshots/v4-s12-answer-miss-skip-b.zip`（3500.6 KB，sha256 `f83a205b…43fdd3`） | `v4-s12-answer-miss-skip-b` | 同上 |
| `v4-s12-reroll` | 2026-12-02 | 178 文件（**S12 语义修订**：卡题不再把科目拉黑，改为**重进同一科目**——用户口径「后退一步再进入就是重新随机题目，所以第二次进入即使是相同科目也没问题」，真机取证 `_build/s12_live/_verify_reroll.py`：连着进 4 次 `研发陪练/LINUX` 拿到 4 道完全不同的题；`core/flow.py` 新增 `MAX_SKIPS=3` 与 `skips` 计数，`skip_subject()` 改走 `_restart_queue(prefer=当前科目)`（`token`/预算不动，已答的量不重算），同一科连跳 3 次才记进 `spent` 换别的科目，`next_quiz()` 每答完一组就清零计数（长科目不会被偶发卡题拉黑）；`core/session.py` 日志与说明改为“退出去重进一次换题”；`tests/test_flow.SkipSubjectTest` 由 3 条改 5 条：重进同科、连跳到上限才换科、答完一组清零、未进科目空跳、没得刷收工） | `_snapshots/v4-s12-reroll.zip`（3502.3 KB，sha256 `0bd76589…79b103`） | `v4-s12-reroll` | 验收：**1069 tests OK**（1067+2；仓内镜像 1065 OK + 1 类跳过）；真机 `_build/s12_live/_verify_skip.py`（46HDU19821003257）：LINUX 首屏「开发人员发现应用程序异常退出…」→ 第 1 次重进「ip 命令可替代 ifconfig…」→ 第 2 次重进「Linux 密码策略 /etc/pam.d/common-password…」→ 第 3 次放弃 LINUX 换 JAVA（token 2、预算 66）；前两次重进全程 token=1、预算 8、`spent` 为空 |
| `v4-s12-reroll-b` | 2026-12-02 | 178 文件（**只补台账行**：正式行回填上一个快照的大小与 sha；代码同上行；真机脚本 `_build/s12_live/_verify_reroll.py`（重新随机取证）与 `_verify_skip.py`（跳科目全链路）及两份结果 `.txt` 留在 `_build` 不进快照） | `_snapshots/v4-s12-reroll-b.zip`（3503.4 KB，sha256 `7edcb9a8…350cd0`） | `v4-s12-reroll-b` | 同上 |
| `v4-s13-package-log` | 2026-12-02 | 178 文件（**日志不再念写死的应用名**：用户反馈「打开的 app 是依据包名，但实际应用并不一定真的叫『数智江南』」——起跑那句改成念包名 `超能模式：启动 App（com.jnbank.jnsg），按「…」进入答题页。`；`core/supermode.py` 删掉 `DEFAULT_APP_NAME`，`normalize_config` 不再产出 `app_name`，并把老 `params.json` 里的这个键摘掉（界面上本来就没有“应用名称”输入框，只有步骤链/包名/科目清单三个文本框），受管键由六个变五个；`core/flow.py` 的 `open()` 改念 `self.package`；`tests/test_flow.OpenTest`、`tests/test_supermode.ConfigTest`（新增 `test_legacy_app_name_is_dropped`）、`tests/test_qt_models` 断言跟着改） | `_snapshots/v4-s13-package-log.zip`（3504.0 KB，sha256 `cb167043…8b445d`） | `v4-s13-package-log` | 验收：**1070 tests OK**（1069+1；仓内镜像 1066 OK + 1 类跳过）；真机 `_build/s13_live/_verify_log.py`（46HDU19821003257）：起跑日志「超能模式：启动 App（com.jnbank.jnsg），按「学习强行 → 信息技术部 → 我的任务」进入答题页。」→「超能模式：只刷 [重点业务]、[科技法规]、[研发陪练]…」→ 进 `研发陪练/LINUX`（token 1、预算 8），全程日志里没有「数智江南」，`params.supermode` 键表已无 `app_name` |
| `v4-s14-app-name` | 2026-12-02 | 180 文件（**日志额外念软件名，同样不写死**：用户要求「额外打印软件名（如果能获取到），但是不要写死」。设备侧没有现成的名字——`dumpsys package` / `pm dump` 只吐 `labelRes=0x7f120086`，于是新增 `core/appname.py`：① `pm dump` 里按 `dataDir` 认领属于本包的 `labelRes`（多条记录按出现次数投票，避开 launcher 的），② `pm path` 取 base.apk，③ 设备自带 `unzip -p` 只抠 `resources.arsc`（2.5MB，不拉上百 MB 的整包），④ 自写的最小资源表解析（全局字符串表 + 包/类型块 + zh-CN 优先）按资源 id 查出字符串；任何一步失败回空串，日志退回只念包名。`core/flow.py` 新增 `app_label()`（结果只算一次），起跑日志改成 `启动「名称」（包名）`；`adb_service._run()` 加 `timeout` 参数（这条链用 8s 短超时，别拖起跑）；新增 `tests/test_appname.py` 12 条（自拼 `resources.arsc` 夹具，不依赖真机）与 `test_flow` 的名字分支 1 条） | `_snapshots/v4-s14-app-name.zip`（3511.5 KB，sha256 `9d49dd8a…3c5bbd`） | `v4-s14-app-name` | 验收：**1083 tests OK**（1070+13）；真机 `_build/s13_live/_verify_log.py`（46HDU19821003257）：设备读名耗时 1.48s，日志「超能模式：启动「数智江南」（com.jnbank.jnsg），按「学习强行 → 信息技术部 → 我的任务」进入答题页。」，落到 `研发陪练/LINUX`（token 1、预算 8）；另按用户要求用 `tools/build.py --no-clean` 打了 onedir 成品供试跑 |
| `v4-s14-app-name-b` | 2026-12-02 | 180 文件（**补自检 + 成品验证**：`main.py` 的 `--self-check` 加 `_self_check_app_name()`——连上手机就先跑一遍“读 App 名”这条链并打印 `[自检] App 名：数智江南（com.jnbank.jnsg）`，读不到只提示不判失败；冻结版因此能自证资源表解析没被 PyInstaller 漏掉。代码同上行 + 这一段） | `_snapshots/v4-s14-app-name-b.zip`（3513.3 KB，sha256 `8a70d421…5a8df2`） | `v4-s14-app-name-b` | 验收：源码版 **1083 tests OK**；`tools/build.py --no-clean` 两轮均通过（构建 191.4s → 108.2s，目录 **584.0MB**、exe 7.8MB），冻结版 `--self-check` 打印「App 名：数智江南（com.jnbank.jnsg）」并「结果：通过」，QML 载入 +2.1s；成品目录 `_build/dist/大扫除小助手/` |
| `v4-s15-card-columns` | 2026-12-02 | 180 文件（S15：**超目标的卡不再被当成没做完**——用户反馈「2 次识别都是重点业务识别不出来……我用打包成品运行的，日志是 `重点业务 56 / ?`，所以去刷重点业务了」，而那一屏实际是 `任务目标 50 / 已练习 56 / 超目标 6 / 112.00%`；真机 `_build/s14_live/_probe_cards.py` 把 OCR 行摊开：这张卡表头被并成 `任务目标．已练习`（中心 x=434）与 `超目标．完成率`（x=773）两格，旧 `_metric_headers` 每格只取第一个指标词 → 「已练习」整列消失、50 与 56 都对到「任务目标」、56 盖掉 50。`core/supermode.py`：`METRIC_WORDS` 加「距目标」、`_metric_headers` 一格里命中多个列名时按字宽切框各估中心、新增 `_read_metrics()`（先按列对位，表头确实缺列才按 x 顺序兜底，两列都在时不许猜，免得把「距目标 8」当已练习）、`Card` 加 `gap`/`over`/`finished`/`finish_note()`（达标三条证据：已练习≥目标 / 完成率≥100% / 超目标>0）；`core/flow.py` 的 `_needs` 改用 `card.finished`，达标日志写全依据；`tests/test_supermode.py` 新增 `LiveCards20261202Test` 6 条复刻这一屏、修 `GroupCardsTest.lines()` 夹具（原来只换数字、完成率恒 184%），`tests/test_flow.py` 新增 1 条 + 改 2 条断言；真机脚本 `_build/s15_live/_verify_over_target.py` 与 `_probe_cards.py` 取证留在 `_build` 不进快照；`docs` §9.2 补勾） | `_snapshots/v4-s15-card-columns.zip`（3518.2 KB，sha256 `8c8e0e1d…38b845`） | `v4-s15-card-columns` | 验收：**1096 tests OK**；真机 `_build/s15_live/_verify_over_target.py`：`读到 3 张任务卡：风险传导 20/0 0.0%；重点业务 50/56 112.0%；科技法规 50/92 184.0%` → 两张超标的都「已达标（…，完成率 112.0% / 184.0%），跳过」→ 进 `研发陪练/LINUX`（60/53，预算 8），四项断言全过；另按用户习惯重打 onedir 成品（`tools/build.py --no-clean`，116.7s / 目录 584.0MB，自检与 QML 两关均过） |
| `v4-s16-adapted-sites` | 2026-12-03 | 180 文件（S16：**DeepSeek 页面适配 + 站点按钮标“已适配/未适配”**——用户反馈「我用打包好的程序登陆了一遍，完全走不动流程」，日志每题都是「内置浏览器没能发出题目：页面上找不到输入框」。四层真机取证（`_build/s16_live/`）：① 登录态其实没问题（profile 副本里 31 个 localStorage 键含 `userToken`，落点就是聊天页），真正的原因是输入框为**没有 id** 的 `<TEXTAREA placeholder="给 DeepSeek 发送消息 ">`，旧选择器 `textarea#chat-input` 必然落空；② 发送键是 `div[role=button]` + `ds-button--primary`，空输入时多一个 `ds-button--disabled` 类、灌完字即消失，原生 `click()` 即可发出（URL 跳 `/a/chat/s/<uuid>`）；③ 只挂 `QWebEnginePage` 时消息列表根本不渲染（textarea 宽仅 28px），换成 `QWebEngineView` 1280×900 后 `.ds-markdown` 立刻有内容。`core/answer/sites.py` 改 DeepSeek 四条选择器（`stop` 清空——生成中与空输入框同为 disabled 态，分不出“还在生成”，稳定判定交给 `_FreshProbe` 的文本 + 条数）；新增 `ADAPTED_IDS=("deepseek","doubao")` 与 `_adapted()`，`normalize_sites` 的默认表/用户覆盖两条路都带 `adapted`；`ui/browser.py` 的 `sites` 透出该字段；`ui/qml/pages/BrowserPage.qml` 把站点按钮拆两行（同一个 `siteChip` Component 给两个 Repeater 复用），文案「已适配 X」/「未适配 X」，未适配的降到 0.75 透明度；测试 +11，`stop` 断言由“必须非空”改为“必须是列表”，`tests/browser_page_child.py` 改用 `childItems()` 可视树捞 Repeater 委托来验两行文案） | `_snapshots/v4-s16-adapted-sites.zip`（3524.4 KB，sha256 `7380dc08…476db5c0`） | `v4-s16-adapted-sites` | 验收：**1107 tests OK**（1096+11）；真机 `_build/s16_live/_accept_deepseek.py` 直接用仓库选择器 + `pagejs` 连发两题：第 1 题 `fill→clicked→输入框清空→2.6s 读到 B`（条数 1），第 2 题同流程读到 `C`（条数 2），第二题未被上一题答案顶替；QML 端到端验到两行文案「已适配 DeepSeek（自检）」/「未适配 自检页」且 QML 告警 0；重打 onedir 成品（122.1s / 目录 584.0MB，`--self-check` 与 QML 两关均过） |
| `v4-s17-cdp-socket` | 2026-12-03 | 180 文件（S17：**CDP 不再连错 App + DeepSeek 虚拟列表**——用户反馈「连续多题都只能用 OCR」，日志每题「CDP 读答题页：16 ms」→「CDP 没读出答题页，回退 OCR 解析」，另有「没等到新回复（页面上还是上一题的答案）」。真机取证 `_build/s17_live/`：① 手机上有两条 `webview_devtools_remote_*`——目标 App（pid 28982）与 NGA 客户端（pid 19815），`latest_socket()` 取最后一个于是 CDP 一直在读 NGA 帖子页（`.card` 恒 0）；`core/cdp.py` 新增 `Cdp(package=...)` + `pick_socket()`，读 `/proc/<pid>/cmdline` 按包名从新到旧认领 pid，一条都读不到才退回旧行为、认出别的 App 却不匹配则抛 `CdpError` 并列出候选；`core/app.py` 把 `supermode.package` 交下去。② DeepSeek 是虚拟列表，`.ds-markdown` 只留可见 5 条，第 6 题起 `count` 恒 5、文本恒 B、消息节点自身无 `data-message-id`，`_FreshProbe` 于是判“没等到新回复”；`core/answer/pagejs.py:probe_js` 的 `id` 改成先看自身 `data-message-id`，没有就往上最多 4 层找 `data-message-id` / `data-virtual-list-item-key`。真机脚本 `_cdp_look.py` / `_cdp_pick.py` / `_deepseek_long.py` / `_accept_answer.py` 留在 `_build` 不进快照；`docs` §9.2 补勾） | `_snapshots/v4-s17-cdp-socket.zip`（3529.1 KB，sha256 `5de9a296…a9e20c`） | `v4-s17-cdp-socket` | 验收：**1116 tests OK**（1107+9；仓内镜像 1112 — `CollectShotsTest` 4 条因真机批次目录不进 git 整类跳过，与 S13 行同口径）；真机 `_cdp_pick.py`：旧逻辑选中 NGA（pid 19815），新逻辑选中 `webview_devtools_remote_28982`，页面 `#/home/dailyExercises`、`.card=1`、`quiz()` 读到「判断题 1/5 Java中一个类可以同时继承一个类和实现多个接口。」两个选项（56ms）；`_deepseek_long.py` 10 题答案恒 B **10/10** 拿到（第 6~10 题 `count` 封顶 5，全靠虚拟 key 10→18 认新消息）；`_accept_answer.py` 用产品 `BrowserAnswerSource` + 真 `source.py`/`wait.py` 连问 6 题 **6/6**（2.0~4.9s）；重打 onedir 成品（166.3s / 目录 584.0MB，`--self-check` 全绿 + QML 1.14s） |
| `v4-s18-result-page-return` | 2026-12-03 | 180 文件（S18：**组结束「再来一组」结果页的返回键被 H5 当成“再来一组”**——用户反馈「卡住了，我看手机是在题目页面，好像是返回上一页面失败？」，日志「按一次返回，离开练习页。」之后是「读到 0 张任务卡：无」×6、「列表翻到底也没找到要刷的卡（翻了 4 屏）」、「没有要刷的科目了」，20 题就收工。真机取证 `_build/s18_live/`：答题页 / 1/5 / 5/5 判分页按返回都直接回列表（`_back_probe.py` / `_group5.py`），而点「完成」落到的 `#/home/dailyAnswerRes`（「返回」+「再来一组」，`detect_state=('group_end', …)`）按返回 0.3s 就跳进新的一组「单选题 1/5」（`_group_end.py`），点「返回」按钮才是 0.3s 回 `#/myTask/index`、0.9s 渲染出 4 张卡（`_back_btn.py`）。`core/flow.py` 新增 `RESULT_BACK` / `LEAVE_TRIES=3` 与 `_result_page()` / `_still_in_quiz()`：结果页改点「返回」、不按返回键；按完必须确认真的离开练习页（还在答题页就再退一次，3 次都不行才交回 `_turn`）；「退出」确认框只在离开答题页之后才认（题干里有「应及时退出系统」）；`tests/test_flow.py` 新增 `ResultPageTest` 2 条；真机脚本 `_probe.py` / `_back_probe.py` / `_repro_end.py` / `_full_group.py` / `_group5.py` / `_group_end.py` / `_back_btn.py` / `_fix_verify.py` / `_where.py` 留在 `_build` 不进快照；`docs` §9.2 补勾） | `_snapshots/v4-s18-result-page-return.zip`（3532.2 KB，sha256 `343a9ec1…94473b2`） | `v4-s18-result-page-return` | 验收：**1118 tests OK**（1116+2；仓内镜像 1114 — `CollectShotsTest` 4 条因真机批次目录不进 git 整类跳过，与 S13 行同口径）；真机 `_fix_verify.py` 走产品代码：`flow.open()` 进「重点业务」答满 5 题 → 点「完成」→ 结果页（`_result_page=True`、`cards=0`）→ `next_quiz()` 22.9s、**返回键 0 次**、点了 `['返回', '重点业务']`、日志「读到 4 张任务卡：…重点业务 50/25 50.0%…」→ 新卡「判断题 1/5」，五项断言全 PASS；手机收尾停在 `#/myTask/index`（重点业务 25/50）；重打 onedir 成品（195.6s / 目录 584.0MB，自检 7.1s + QML +2.7s） |
| `v4-s19-inferred-target` | 2026-12-03 | 180 文件（S19：**任务目标那一格漏读时按完成率反推**——用户贴日志问「为什么这里写的科技法规是问号？」，那一行是 `读到 4 张任务卡：…科技法规 ?/16 32.0%…`；`?` 是 `Card.summary()` 的 `目标/已练习 完成率` 里目标格没读到（上一轮同一张卡读到 50），`_read_metrics()` 的按 x 补位只在 `practiced is None` 时启动、这次 `16` 已被认成「已练习」，于是 `flow._needs` 判「读不到任务目标，跳过」——明明还差 34 题。改法：`core/supermode.py` 新增 `_infer_target()`（`已练习 / 完成率` 反推，要求取整后重算完成率差 ≤ 0.05、目标 ≥ 已练习、「距目标」对得上，否则留空）、`Card.inferred` 标记、`cards()` 扫完整屏后统一补推；日志写「任务目标 50（按完成率反推）」。`tests/test_supermode.py` 新增 `InferredTarget20261203Test` 5 条、`tests/test_flow.py` 新增 `InferredTargetFlowTest` 1 条） | `_snapshots/v4-s19-inferred-target.zip`（3535.6 KB，sha256 `44106d33…8435fd`） | `v4-s19-inferred-target` | 验收：**1129 tests OK**（实际新增断言 6 条；`tests.test_supermode` 被 discover 与 `test_flow` 各导入一次，`Ran` 涨 11）；真机 `_build/s19_live/_infer_verify.py` 走产品代码：同一张「科技法规」（真值 50/16/32.0%，距目标 34）只删掉「50」那一框后反推回 50、`_needs` 不再跳过、`_begin` 日志「（按完成率反推）」、预算 38，**8 项全 PASS**；金标 rapid 8/8、题干相似度 1.000；重打 onedir 成品（118.2s / 目录 584.0MB，自检 6.3s + QML +2.6s） |
| `v4-s20-aggregate-only` | 2026-12-04 | 180 文件（**大科目汇总只有科目维度，数字不再读进任务卡、也不再拿它反推目标**——用户纠正「有大科目和小科目层级的，大科目完成率按『已完成小科目数 / 总科目数』算，已练习题目数是各小科目题目数累加，这两个数字的运算无实际意义」；真机「研发陪练」汇总行是 `138 / 33.33%`，按 S19 反推得 414、三重校验全过，却是假数。`core/supermode.py` 新增 `_subject_dimension(headers)`：表头只有「已练习/完成率」、没有「任务目标」、也没有「距目标/超目标」→ 判为科目维度；`cards()` 采纳表头前先过这道判定，是科目维度就一个数都不读，且若这张卡自己一个数都没读到就打 `Card.aggregate = True`（自己已经读到数的不打，免得把 S19 该反推的卡一起挡掉）；反推循环加 `and not card.aggregate`；`summary()` 打「（科目维度）」；`core/flow.py:_needs` 对 aggregate 卡单独记「只有科目维度汇总（完成率 = 已完成小科目数 / 小科目总数），换不出题目目标，跳过。」，与「读不到任务目标」在日志里分得开。`tests/test_supermode.py` 新增 `AggregateDimension20261204Test` 5 条（夹具取真机坐标，含「科技法规数值行整行漏读 + 研发陪练汇总表头紧跟在 261px 处」这个最危险组合，以及 `_infer_target(138, 33.33) == 414` 这条“假数自洽”的定钉子）、`tests/test_flow.py` 新增 `AggregateDimensionFlowTest` 1 条） | `_snapshots/v4-s20-clean-stem.zip`（3541.9 KB，sha256 `2336b6e5…88bad1`；本轮两个提交共用这一份快照，快照取的是最终状态） | `v4-s20-aggregate-only` | 验收：**1140 tests OK**（实际新增断言 6 条；`tests.test_supermode` 被 discover 与 `test_flow` 各导入一次，`Ran` 涨 11）；真机截图离线回放 `_build/s20_live/_replay_cards.py`：4 张卡、数字与改前一致、「研发陪练」汇总行仍不建卡；`_build/s20_live/_probe_java.py` 在真机列表上连读 8 屏（它直接 `ENGINE.ocr()`、没走 `engine_ocr` 所以没抹水印，第 0 屏「重点业务」被水印数字读成 `target=57917`）；同一帧改走产品路径 `engine_ocr` 复核：`重点业务 50/50`、`科技法规 50/51`、`JAVA 100/38` 全部正常，产品侧无此问题 |
| `v4-s20-clean-stem` | 2026-12-04 | 180 文件（**带代码块的题，CDP 题干只交干净原文**——用户报「CDP 和代码块逻辑冲突了，这道题有代码块的」；真机取证：同一个题干节点 `textContent` 372 字、`innerText` 205 字、屏显 205 字，多出来的是隐藏副本，另外还拼进了代码块右上角的「复制」按钮文案与语言标签 `java`（`}javapublic class Test {`）。`core/cdp.py:JS_QUIZ` 不再取 `textContent`，改按节点拼：`codeText(pre)` 先找 `pre` 相邻兄弟里的 `TEXTAREA` 取 `value`（页面自带的干净原文），没有就克隆 `pre`、删掉 `button,.copy-btn,b.name,.line-numbers-rows,.hljs-pre-blank` 再取 `innerText`；`collect()` 递归跳过 `TEXTAREA/SCRIPT/STYLE`、`PRE` 走 `codeText`、`BR` 换行；`stemText()` 把 3 个以上连续换行折成 2 个；新增 `stem_raw_len` 留着观测“去掉多少冗余”。`clean_stem()` 加三重兜底：去「复制」→ 剥 `}javapublic` 这种粘接的语言标签 → 尾部整段重复且含 `{};()` 才砍。`tests/test_cdp.py` 新增 `DirtyCodeStem20261204Test` 9 条，夹具 RAW 就是真机那 366 字原文、期望 CLEAN 190 字） | 同上 | `v4-s20-clean-stem` | 验收：`tests.test_cdp` 59 OK，全量 **1149 tests OK**；离线 QtWebEngine（与本项目 WebView 同一套 Chromium 内核）里直接跑 `JS_QUIZ`，按真机 DOM 还原的页面两种形态（有/无 textarea）各 8 项断言 **16/16 PASS**（`_build/s20_live/_js_check.py`）；真机 `_build/s20_live/_live_verify2.py` 走产品代码，第 2 轮抓到一道带代码块的单选题（屏上有 `java` 标签 +「复制」按钮 + 行号槽），`stem_raw_len` 151 → 送 AI 的 `stem` 102 字，只剩题面 + 一行代码（去掉 49 字冗余），`_live_check2.py` 按通用口径复核 **10/10 PASS** |
| `v4-s21-stop-source-and-runlog` | 2026-12-04 | 180 文件（**停止入口只留「窗口内 Esc」与「紧急停止」按钮，停止写清来源、运行日志落盘**——用户问「为什么只答了 10 题就结束」：成品目录里一个日志文件都没有，抓窗口才看到「收到停止指令，正在安全退出…」，而这句的入口有三个，分不清；再按用户「改成仅这两种形式」删掉 keyboard 全局 Esc（`ui/app.py` 去 `_setup_global_esc`/`_release_hotkey`、`requirements.txt` 去 `keyboard`），`Automation` 只留 `stopWith(source)`，`LogModel` 每行同时写 `logs/run_YYYYmmdd_HHMMSS.log`。**1155 tests OK**，重打 105.4s / 584.0MB / 自检通过，成品首启生成 `logs/run_20261204_152623.log` 且不再有「已启用全局 Esc 监听」那行） | `_snapshots/v4-s21-stop-source-and-runlog.zip`（3549.2 KB，sha256 `f511d75d…7b6c`） | `v4-s21-stop-source-and-runlog` | 验收：**1155 tests OK**（1149 + 6：`LogModelTest` 落盘 4 条、`stopWith` 来源 2 条；`tests.test_automation` 34 OK）；QML 探针 `_build/_now/_qml_probe.py` 调 `Automation.stopWith("QML 探针")` 无报错（`qml errors: 无`、`stop event set: True`）；成品实测 `logs/run_20261204_152623.log` 首行是 `>>> 日志文件：…`，且日志里不再有「已启用全局 Esc 监听」；关窗退出会在日志写「收到停止指令（关闭程序）」 |

> 每完成一步在此表追加一行；同一阶段重做用 `-b` 后缀，历史行永不删除。
> （2026-11-25 修正：自 `v4-s3-row-fit` 起每行之间被插入了空行，把一张表拆成了几十段；已去掉这些空行，行内容一字未改。）

---

## 9. 下一步待办

> 2026-11-25 整理；A1/A2/A3（`v4-s3-closeout`）已完成，从 S4.0 接着走。

### 9.1 S4 core 分层 + Session 门面（主任务，建议拆 6 拍）

现状：`OCRApp(DeviceMixin, VisionMixin, AiBridgeMixin, AutomationMixin, UIPanelsMixin,
CalibrationMixin)`，业务约 2100 行全挂在 `self` 上，S4 一行未动。

- [x] **S4.0 前置夹具**（2026-11-25，`v4-s4-preflight`）：真机 5 题序列 + hooks 协议落地
  - `tests/fixtures/replay/`：`manifest.json` + `frames/`（10 张 1080×2310 原图，每题
    `q00N` 题面 + `00N` 判分页）+ `ocr/`（同一批图用 `tools/replay.py --dump-json` 录的
    OCR 结果）。**每题只留 2 帧**：截图时点就在选项点击之前，“点击前”与题面同帧，
    提交中那一页真机从未留存（`s_submitted` 那条是 1440×3200 的另一次标定）；金标取自
    同批次 `题目与答案.md`，`ai_answer` 记“AI 全对时该回什么”，S4.1 的基线就靠它
  - `tests/__init__.py` 新增 `load_replay()`：读 manifest 并把每步的 OCR 行摊平成
    `[(box, text)]`，FSM 测试直接注入，不跑 OCR、不碰手机
  - `core/hooks.py`：`SessionHooks` 四个回调的空实现（契约写在同一处：工作线程调用、
    `frame` 只读、`stats` 是拷贝、`on_state` 首帧 `prev=None`）+ `NULL_HOOKS` +
    `emit()` 统一容错——某个回调抛异常只丢一条通知并转成 on_log，不让自动化停摆
  - `tests/fakes.py`：`FakeAdb`（按序吐帧、默认重复末帧、`fail_screencaps` 注入掉线、
    `tap/swipe` 只记录不改帧）+ `RecordingHooks`（四个回调全记录）
  - 测试：`test_replay_fixture.py` 8 条（帧尺寸/状态/字母/答案/AI 答案合法性，答题页与
    判分页互证）、`test_session_hooks.py` 8 条（含回调抛异常后仍能继续 on_log）、
    `test_fake_adb.py` 13 条（帧序、取整、掉线不消耗帧号）
- [x] **S4.1 骨架**（2026-11-25，`v4-s4-session`）：`core/session.py` + `core/device.py`
  - `core/device.py`：手机侧唯一入口（`screencap / tap / swipe / scroll / screen_size`），
    锁、`AdbError`、日志三件事都在这里收口。两种失败语义沿用 V3.4：截图失败返回 `None`
    （主循环记一轮失败，连续多次才停），点击失败返回 `False`（由调用方决定放弃本题）
  - `core/session.py`：`Session(adb, config, hooks, ocr=, answerer=, device=, clock=, waiter=)`。
    四个依赖全部可注入——OCR 换成夹具里的录制行、答案换成查表函数、时钟与等待换成
    `FakeClock`，于是“跑 5 题”既不打手机也不跑模型。跨轮现场从 `OCRApp` 搬到显式字段：
    `answer_ctx / last_answer / last_tapped / pending_record / last_result_fp`
  - 状态分支与 V3.4 一一对应：`question`（解析→取答案→逐个点选项，同题再进入复用答案并
    跳过已点字母、同行反选保护）→ `submitted`（点“确定”）→ `result`（读正确答案、与作答
    对比、指纹去重防重复计数、点“下一题/完成”）→ `group_end`（点“再来一组”）
  - **有意留空的三块**（拍数已排好，不在此处半做）：竖带补槽位/末行探针/判分页标签行重认
    属 S4.2；AI 发送与提纯属 S4.3；长题滚动采集、判分页下滚补读、提交轮询
    （`_wait_and_submit`）、题目导出属 S4.4。提交这一步暂由主循环的 `submitted` 分支兜住，
    真机上只比原轮询晚一轮（≤0.5s），不影响答对与否
  - 测试 27 条：`test_device.py` 14 条（抢不到锁不碰 adb、异常路径也放锁、滑动起止点按
    `LayoutProfile` 算、点空坐标只记日志）+ `test_session_fsm.py` 13 条。FSM 测试的期望值
    由夹具独立算一遍（`parse_question_page` 的选项坐标 + `detect_state` 的按钮中心）再与
    `FakeAdb.taps` 逐项对齐，**点击序列 13 次完全一致**（8 次选项 + 5 次翻页按钮）
  - 离线冒烟（真实 rapid 引擎、10 帧真机图，脚本用后即删）：5/5 题、点击序列一致、
    判分页读到的答案 `['B','B','A','A,B,C,D','B']` 与同批 `题目与答案.md` 全等；整页 OCR
    1828–3406ms/帧，即 S3 已记录的“单图 ≤1200ms 未达成”，按既定口径接受现状
- [x] **S4.2 Vision 去化**（2026-11-26，`v4-s4-vision`）：`VisionMixin` → `core/vision.py`，
  只吃 `ocr` 引擎与 `hooks.on_log`，彻底不碰 `self.ui`
  - `core/vision.py`：`Vision(hooks=None, ocr=None, cache_size=4)`，外部依赖只剩两个——
    `ocr(frame) -> [(box, text)]`（缺省走 `core.ocr` 的 `get_ocr()`）与 `hooks.on_log`。
    整页识别带 MRU 帧缓存（`np.array_equal` 判同帧，命中记 0ms 并打“帧缓存”），
    `ocr_note()` 出“，耗时 1235ms”，`ocr_region()` 走 `core.ocr.roi` 并把坐标移回整页
  - 解析链整条搬入：`parse_page`（竖带补槽位 → 末行探针 `options_complete` /
    `needs_tail_probe`）、`detect_slots`（`pick_band_slots` 宽度自适应 + `prefer_new`）、
    `correct_answer`（整页读不到才按 1/2/3/6 倍裁标签行重认，命中打“取回：C（3x）”）；
    `detect_state / box_center / extract_correct_answer` 静态委托 `core.state`
  - 三个纯文本函数从 Session 私有实现收敛到本模块（与计划不同，理由见下）：
    `normalize_answer / question_key / result_fingerprint`。它们只处理文本、与设备无关，
    放在“看图”旁边比放在“跑流程”里更容易复用
  - `vision.py` 变薄壳（298 → 189 行）：每个方法一行委托 `self._vision_core()`，
    `_LogHooks` 把 `self.log` 适配成 `hooks.on_log`，老外壳的调用点一行都不用改；
    `_screenshot_ocr / _save_question_shot / _save_result_shot / _find_option_on_screen`
    仍留在 mixin（要么要 UI 的帧、要么要 Tk 的 log），归 S4.5
  - `core/session.py` 切到 `self.vision`（391 → 352 行）：删掉 S4.1 的 `_engine_ocr` /
    `_normalize` / `_question_key` / `_result_fingerprint` 与 `last_ocr_ms`，同一份逻辑
    不再有两处实现；`_enter_state` 的耗时后缀改由 `vision.ocr_note()` 提供
  - 测试：新增 `test_vision.py` 11 条（真机 5 张答题页字母与 manifest 全等、判分页
    state/答案、整页读到不重认、1x/2x 失败 3x 成功、四档全失败、无标签行不裁图、
    `frame=None`、三个纯文本函数）；`test_parse_page.py` / `test_ocr_roi.py` /
    `test_question_shot.py` / `test_session_fsm.py` 的被测对象随之从 mixin 迁到 `core.vision`，
    **全量 315 tests OK**（上一拍 304，+11）
  - 接口兼容：`VisionMixin` 方法名与签名不变，`_detect_state` 仍是实例方法
    （`test_state.py` 以 `VisionMixin._detect_state(stub, ...)` 调用）
  - 验收：金标 rapid 8/8、相似度 1.000（整页 OCR 1629–5418ms，与 S4.1 同量级未变慢）；
    审计最近 3 批 30 张七项全 0
- [x] **S4.3 AiBridge 去化**（2026-11-26，`v4-s4-aibridge`）：剪贴板 / pyautogui / 截图抽
  `DesktopDriver` 协议 + `FakeDesktop`，`_send_question_to_ai` / `_grab_ai_page` /
  `_wait_ai_answer` 才能单测
  - `core/aibridge.py`：`DesktopDriver` 六个动作（copy / click / hotkey /
    move_to / scroll / grab）+ `PyAutoGuiDesktop`（pyperclip + pyautogui + mss，
    三个库推迟到实例化才 import）+ `AiBridge(config, hooks, driver, ocr, waiter,
    should_stop, shot_saver, clock)`
  - 四个动作整条搬入：`send_question`（剪贴板 → 点输入框 → Ctrl+V → 点发送，
    换问法时追 tip）、`scroll_to_bottom`（滚 `AI_SCROLL_CLICKS` 格后等页面稳定）、
    `grab_page`（ROI 取整；未标定直接 None，不碰屏幕）、`read_answer`（Prompt
    头定位气泡 → 最低选项行定气泡底 → 其下取答案行 → 严格轮过滤非选项字母 →
    宽松轮取交集 → 气泡离屏取最下行 → 失败转储）、`wait_answer`（超时内轮询，
    auto_scroll 时每次重试前重滚，停止后不再补识别）
  - `ai_bridge.py` 降为薄壳（213 → 71 行）：每个方法一行委托单例 `_ai_bridge()`，
    标定坐标 / ROI / stop_event / `_interruptible_sleep` 全部作为参数传入；
    `_save_ai_page_shot` 留在外壳（要 `stats` 与 `_shot_dir` 才能命名），
    core 只提供 `shot_saver` 钩子
  - `core/hooks.py` 新增 `LogHooks`（把单个 `self.log` 适配成 `on_log`）：
    S4.2 时 `vision.py` 里的私有 `_LogHooks` 一并改用它，适配器只留一份
  - `tests/fakes.py` 新增 `FakeDesktop`：五个动作全记录，`frames` 按序吐帧
    （用尽重复末帧），`frames=None` 时始终 None（未标定 / 截不到屏）
  - 测试：新增 `test_aibridge_core.py` 22 条（发题 3 / 滚动 2 / 截屏 2 /
    提纯 8 / 轮询 5 / 驱动契约 2）；`test_ai_bridge.py` 从 9 条改为 8 条，
    只留外壳接口（坐标与 ROI 传对、单例复用、存图命名、无目录静默）与
    `_note_answer_miss` 两条，**全量 336 tests OK**（上一拍 315，+21）
  - 验收：金标 rapid 8/8、相似度 1.000；审计 30 张七项全 0；真引擎冒烟用
    `screenPNG/AI全页面图/PixPin_2026-10-15_10-24-27.png`（549×675）读出 17 行、
    定位气泡后取到答案行「A」，与旧实现一致（脚本用后即删）
  - 与计划不同：`_save_ai_page_shot` 未搬（命名字段在外壳，归 S4.5）；
    Session 暂未接 AI——真正接入答题分支要等 S4.4 把 Automation 搬过来
- [x] **S4.4 Automation 去化**（2026-11-26，`v4-s4-automation`）：V3.4 留在
  `AutomationMixin` 里的最后一截搬进 core，外壳真正切到 Session
  - `core/session.py`（353 → 701 行）补齐 S4.1 有意留空的四块：
    - 长题：`_collect_scrolled`（≤ `MAX_LONG_Q_SCROLLS` 屏，合并选项 / 题干尾部 /
      “字母 → 屏号”；无新内容即判页末）+ `_click_answers_scrolled` /
      `_scroll_to_screen` / `_find_option`（先点离当前屏最近的字母，定位失败
      相邻屏补试，仍找不到弃题点 A）
    - 判分页补读：`_reveal_correct_answer`（答案被切在屏外才下滚一屏再读，
      判重指纹仍用滚动前的行）
    - 提交轮询：`_wait_and_submit`（`deadline = max(timeout, 2s)`，每 0.5s 截帧判态；
      `submitted` 点“确定”，`result` 直接放过；超时只记日志）
    - 导出与截图：`_record_result` / `_finish_export`（0 题只用 `rmdir` 清本次空目录）、
      `_shot(role, frame)`（`result` 用 `answered`，`question` / `ai` 用 `answered+1`）、
      `_save_result_shot`（等“加载中”消失）
  - `answerer` 契约升级为 `(question, options, miss)`：`miss > 0` 表示上一轮没读到，
    由答案来源换问法；`_note_answer_miss` 的连续失败早停因此进 core
  - `core/aibridge.py`（321 → 367 行）新增 `AiAnswerSource`：拼“题干 + A. …/B. …”→
    `send_question`（miss 附 `AI_RETRY_TIP`）→ 等 `ai_wait_ms` → `auto_scroll` 时先滚页末 →
    `wait_answer(set(options), roi, scroll_pos)`；标定坐标构造时快照。`AiBridge._wait`
    公开成 `sleep()`
  - `core/vision.py`（238 → 256 行）新增 `find_option(letter, ocr_lines, frame_w)`：
    左侧竖带优先、竖带内取最靠上；截帧归调用方
  - `automation.py` 568 → 107 行：只剩 `_main_loop` / `_build_session` /
    `_answer_source` / `_save_shot`（q / 无前缀 / ai 三种命名）/ `_save_ai_page_shot` /
    `_ShellHooks`；停止信号与外壳共用一个 `Event`，`stop_task` 一行未改
  - `vision.py` 189 → 87 行、`ai_bridge.py` 71 → 61 行：清掉已搬走的
    `_find_option_on_screen` / `_save_result_shot` / `_save_question_shot` /
    `_screenshot_ocr` 与旧存图实现
  - `ocr_app.py`：`self._session` 落地，删 7 个跨轮字段与 6 行启动重置
    （答案缓存 / 判分指纹 / 长题屏号从 S4.4 起由 Session 持有）
  - 测试 **363 tests OK**（上一拍 336，+27）：新增 `test_session_flow.py` 22 条
    （提交轮询 4 / 长题采集 3 / 长题点击 3 / 连续 miss 2 / 截图回调 4 /
    `find_option` 3 / `ready` 闸门 3）；`test_records` / `test_question_shot` /
    `test_option_warning` 重写为 Session 版；`test_ai_bridge` 只留外壳委托 4 条；
    `test_session_fsm` 改三参数 answerer 并打桩 `_wait_and_submit`（回放镜头没有
    “提交中”帧，真实轮询由 flow 测试与冒烟覆盖）
  - 离线冒烟（`_build/smoke_s44.py`，用后即删）：`AutomationMixin._main_loop` →
    Session → 真实 `AiBridge` 发题 → 导出 → 截图，39 项检查全过。回放每道题插一张
    合成“确定”帧（题图改一像素 + 顶部“确定”行），于是提交轮询也是真的：
    15 帧 / 动作 18 次（选项 8 + 确定 5 + 翻页 5）与夹具推算逐项一致；
    md 正确答案 B/B/A/A,B,C,D/B 与金标全等；截图 q001–q005 与 001–005 各 5 张
  - 验收：金标 rapid 8/8、相似度 1.000；审计 30 张七项全 0；改动/新增的 14 个
    py 文件全部 CRLF
  - 与计划不同：没有新建 `core/automation.py`——S4.1 已把状态机放在
    `core/session.py`，再开一份只会造成双实现；截图拆成“决定在 core、命名在外壳”
- [x] **S4.5 Tk 适配器**（2026-11-26，`v4-s4-tk-adapter`）：外壳现场与 core 之间只留一层
  适配器，`automation.py` 退场
  - `core/app.py`（新建 123 行）：`RunWorkspace.open()` 按三个开关建任务目录（日志四句与
    V3.4 逐字一致）、`save_shot()` 的 q / 无前缀 / ai 命名、`ai_shot_saver()` 的单帧入口、
    `build_session()` 显式组装（device / lock / stop_event / ready / workspace 全从参数来）
  - `ocr_app_tk.py`（新建 79 行）：`TkHooks`（四回调 → `app.log` / `app.stats` /
    `_last_state`）、`TkShell.build_session()` / `run()`、`build_app()` / `run()`；顶层
    不 import Tk，OCRApp 的 import 放进函数里躲开循环依赖
  - `automation.py` 107 → 删除；`OCRApp` 基类 6 → 5（去 `AutomationMixin`）
  - `ocr_app.py` 477 → 451：删 `_run_dir` / `_shot_dir` / `_exporter`，20 行目录搭建换
    `RunWorkspace.open(SHOT_DIR, self.cfg, self.log)`，线程 target 改 `self._shell.run`
  - `ai_bridge.py` 61 → 54：`shot_saver` 改指 `workspace.ai_shot_saver(stats)`，删
    `_save_ai_page_shot`；`main.py` 6 → 10 只调 `ocr_app_tk.run()`
  - `tools/sync_release.py`：清单 `automation.py` → `ocr_app_tk.py`
  - 测试 **383 tests OK**（+20）：`test_app_core.py` 12 条（开关组合 / 目录名 / 日志顺序 /
    两级失败降级 / build_session 六种接线）、`test_tk_shell.py` 8 条（hooks 回写 /
    标定快照 / run 的正常与异常收尾）；`test_question_shot` 改测 `RunWorkspace`
  - 离线 Tk 冒烟 25 项全过（`_build/tk_smoke_s45.py`，用后即删）：真窗口 0.18s（冷启
    1.72s）、Session 与外壳共用 cfg / stop_event / adb_lock、hooks 回写、`001_` 落盘、
    主循环进出、on_close 正常
  - 日志字段对照：S3 真机 5 题 27 类行 → 当前代码 **27/27 有出处**；回放 68 行与真机
    111 行的差额全部是 AI 侧日志 / 存图开关 / 提交打桩，不是缺字段；唯一措辞变化是
    S4.1 起 tap 行加中文引号（`已点击“选项 A” (540, 823)`）
  - 验收：383 tests OK；compileall 73 文件；金标 rapid 8/8、相似度 1.000；审计 30 张
    七项全 0；改动/新增 15 个 py 全部 CRLF
  - 与计划不同：适配器 79 行而非 ~50 行（hooks 回写与组装也在里面，S5 删 Tk 时不必
    重写）；`automation.py` 整份删除而非留空壳
  - 真机补跑（2026-11-26 09:52 开跑，10 题 → `screenshots/20261126_095237`）：**8 对 2 错**，
    27 类日志字段逐项对上；截图按新口径落盘（`q001..q010` 题图、`001..010` 判分图、
    无 `ai` 图）；Q4 判分页「本屏未读到正确答案 → 下滚一屏 → 滚动后读到 A」，
    即 S3 挂账的 `NOCORRECT` 真机兜底首次实证
  - Q4 定因（解析，已修，`v4-s4-option-bottom`）：代码填空题把 A/B/C 正文顶到屏高
    81%~99%，该页无“查看提示”行，选项区按 `option_zone_end_ratio=0.75` 一刀切 →
    `zone` 空 → 三个选项只剩槽位、文本全空，AI 收到空选项只能瞎猜（答 C，标答 A）。
    OCR 47/47 行与竖带 A/B/C 槽位都没错，丢在“截断线”上。修法：有槽位时以最后一个
    槽位 + `row_tol_ratio` 放宽，仍为空再退化为不截断；`tests/test_option_bottom.py` +4
  - Q10 定因（题面，无解）：被考 App 把选项里的 `List<T>` 当 HTML 标签吃掉，屏幕上
    四个选项都是 `List。`；程序已按“选项文本全部相同”告警，属题面残缺，工具链不追
  - 真机第二轮（2026-11-26 10:26 开跑，10 题 → `screenshots/20261126_102601`）：**8 对 2 错**，
    错题 Q5（代码片段）与 Q8（二维数组多选）都是题面在手机上就残缺（Q5 代码行被屏幕右缘
    裁断、Q8 的 A/B 渲染后同为 `length是2`），日志与截图逐字对上，解析侧无缺陷
  - S4.7 两个小改进（`v4-s4-two-fixes`，真机第二轮暴露的两处“工具链没吭声”）：
    - 选项文本“部分重复”也告警：按去噪文本分组，全部相同说原话、部分重复说
      「选项文本重复（A/B 都是“…”）」；空选项不参与比对
    - 代码行右缘截断标注：新增 `quiz_parser.edge_cut_lines`（右边界 ≥0.85 屏宽 +
      行内 ASCII 占比 ≥0.85 + 行尾未闭合，三条同时成立）与 `Session._mark_edge_cuts`，
      只在**发给 AI 的文本**里标 `…（屏幕右缘截断）`，导出与去重仍用干净题干；
      子串对不上时退回末尾整体说明
    - 顺带定案：`adb.screencap()` 与工具链都是 RGB，`cv2.imdecode` 是 BGR；用 BGR 喂
      `engine_ocr` 会把深蓝正文当水印抹掉（q005 28→19 行、选项 4→1，q004 选项 0→27），
      临时探针一律先用 PIL

每拍固定验收：全量 tests + 金标 rapid 8/8 + `python tools/audit_screens.py`（最近 3 批）。

### 9.2 之后阶段（顺序固定，不展开）

- [x] **S5.1 空壳**（2026-11-26，`v4-s5-qt-shell`）：`ui/` 包 + `Main.qml` + 窗口尺寸/位置/置顶记忆，
  `main.py --qt` 与 Tk 并存
- [x] **S5.2 主题与组件**（2026-11-26，`v4-s5-theme`）：`Theme.qml` 单例（4 套主题深色平移）
  + `Card / NavRail / PrimaryButton / ToggleRow / SlimSlider / StatusPill / LogPanel` 七个组件
  + `qmldir` + `ui/theme.py` 归一化；`Main.qml` 先做成 NavRail + 组件预览页；MAA 观感参数见 §4 的 S5
  + *5.2b*（`v4-s5-theme-light`）追加第 5 套 `light`：白卡 + 浅灰底，语义色随底色加深；
    Tk 侧遇 `light` 静默回落（S5.5 删 Tk 后自然消失）
  + *5.2c*（`v4-s5-theme-light-default`）把 `light` 升为默认（开箱浅色）；色点顺序改为
    浅色 → 深色 → 其余三套；Tk 用“请求键 / 生效键”隔离，落盘不会被回落值覆盖
- [x] **S5.3 预览画布**（2026-11-26，`v4-s5-preview-canvas`）：`PreviewItem(QQuickPaintedItem)`
  ——numpy → `QImage`（不转 PIL）、`QPainter` 直画叠加层（OCR 框 / 选项竖带 / A-B-C 槽位 /
  点击点 / 判态文字）；帧率目标 30fps；验收：真机预览可见、叠加层与 Tk 版一致
  + *5.3* `core/overlay` 抽出 8 个几何纯函数供 PIL / QPainter 共用（坐标只写一遍）；
    新增 `ui/preview_source.py` 后台 5fps 抓帧；`Main.qml` 加 272px 竖屏预览栏；
    `hooks.on_frame` 契约不动，`debug` 作为 `PreviewItem` 可选入参留给 S5.4
- [x] **S5.4 四页**（2026-11-26，`v4-s5-four-pages`）：设备 / 答题 / 日志 / 设置；
  参数双向绑定 + 800ms 防抖写回；主题切换接设置页并写 `params.ui_theme`；
  用 `Loader` 按页懒加载（首屏 1.16~1.21s）；删掉当前的组件预览页
  - 与计划不同：页面内部依然叫“设备 / 答题 / 日志 / 设置”，但顶部导航改成了
    左侧 72px 图标栏（空间留给右侧常驻预览）；`preview_source` 原来 `stop(1.0)` 再
    `start` 换设备，S5.4 收尾改成 `switch()`（主线程不再 join）；置顶重建原生窗口时
    必须补齐标题栏四个 hint，否则右上角三个按钮全没
- [x] **S5.5a 框选器 + 自动化接线**（2026-11-27，`v4-s5-selector`）：`CaptureOverlay.qml` + `ui/capture.py` + `ui/automation_model.py`；
  答题页两个运行按钮通电、标定四项可走；Tk 仍在（下一步删）
- [x] **S5.5b 切默认入口**（2026-11-27，`v4-s5-tk-removed`）：删 Tk 全套 9 个模块 + 2 个测试；
  `main.py` 只走 Qt（`--qt` 仅兼容）；复测冷启首帧 **1.70s** / 热 **1.25s**
  （上一轮 1.58s / 1.29s；冷启多出的 0.12s 与热启相当，属首帧前的固定开销，Packaged 后要 < 1.5s）
- [x] **S6a 提取 / 站点 / 稳定判定**（2026-11-27，`v4-s6-answer-rules`）：新增 `core/answer/`
  三模块 + 测试 57 条 + 语料 27 条；语料 **27/27 = 1.000**（要求 ≥95%，负例全未猜出）；
  本拍不改运行期行为
- [x] **S6b-1 内置浏览器外壳**（2026-11-27，`v4-s6b-browser-shell`）：`BrowserPage.qml` + 常驻
  `browserLoader` + WebEngine 在 `QGuiApplication` 之前初始化 + profile 落 `%LOCALAPPDATA%`；
  `hidden` / `setHidden` 与 JS 属性通道打通；**600 tests OK**；切页不销毁有机器证据
- [x] **S6b-2 接线**（2026-11-27，`v4-s6b2-answer-wiring`）：`params.ai_mode` 双模式 +
  `BrowserAnswerSource` 接线 + 运行期隐藏/恢复 + 设置页与答题页按模式切换；
  **646 tests OK**；真机文心一言 **5/5**（A/B/C/D/ABD，3.2~5.5s）；真机又摸出三条
  判定缺陷（发送键可用性不可作结束信号、`send_ok` 谎报、流式占位词）并修掉
- [x] **S6b-3 豆包发送修复**（2026-11-27，`v4-doubao-send-fix`）：灌字与点发送拆两次 JS +
  四步循环复核（`SEND_ROUNDS=3`）+ 发不出去就 `fatal` 停机 + 回复选择器改
  `[class*='receive'] > div > div:first-child`；**663 tests OK**；真机豆包 **5/5**、叫停 0.1s
- [x] **S6b-4 代码块取回**（2026-11-27，`v4-code-block-copy`）：`core/codeblock.py` 点题目
  代码块「复制」取原文（剪贴板哨兵防“复制了但内容相同”）+ 修两处选项丢字 + 归属规则收成一份；
  **686 tests OK**；真机取回 `SELECT * FROM employees WHERE salary > 10000;` 并答对 B
- [x] **S6b-5 整组真机回归**（2026-11-27，`v4-s6b5-batch-regress`）：browser 模式 6 题整组（含组末
  「再来一组」）+ 叫停，题目随机所以验模块接缝；两轮暴露的缺陷都修在根上——折行选项归属改
  **区间规则**（`_attribute_rows`）、“新回复”判定改用**助手消息条数**（`Probe.count`，相邻两题
  同答案不再误判“没回复”）；**692 tests OK**、金标 8/8；真机 **6/6**（A/A/D/A/B/A，含两次代码块
  「复制」）、叫停 0.2s、导出 md/xlsx 与统计一致
- [x] **S6b-6 体验修补**（2026-11-27，`v4-s6b6-console-preview`）：`ui/console.py` 把控制台切到
  UTF-8 并镜像到日志页（含原生 fd 2 管道、preload 噪音两边都滤）、预览改**退避重试**（不再一次
  失败就退线程，设备后插上自动出帧）、勾了「关闭手机屏幕」时明说预览会停帧、`launch_scrcpy` 按
  设备端 `@scrcpy_<scid>` **跨进程去重**（点连接不再多一个窗口）；**711 tests OK**；GUI 心跳
  最大 63ms（无阻塞）、打开软件 `scrcpy.exe` 0→0、残留会话时 1→1（跳过启动）
- [x] **S6b-6b 关屏结论更正**（2026-11-27，`v4-s6b6-screenoff-note`）：真 scrcpy
  （`--stay-awake --turn-screen-off`）下 `screencap` 仍出实时帧（三帧 sha 全不同），旧结论
  “关屏冻结预览”来自 `keyevent 223` 的不等价实验；连接日志改成“手机屏会熄灭、预览不受影响”，
  新增一条测试盯住这句；**712 tests OK**
- [x] **S7.1 超能模式纯函数层**（2026-11-30，`v4-s7-supermode-rules`）：`core/supermode.py`
  + `tests/test_supermode.py` 23 条——`find_text`（完全相等>前缀>包含、取最上）、
  `dashboard_rows`/`pick_pending`（y 邻近聚行、进度正则吃全角斜杠、**默认要求带按钮**）、
  `dhash`/`distance`/`is_stable`（64 位，阈值 6）；**735 tests OK**；真机 10/10 命中 0px 误差、
  同屏距离 0 / 异题 12 / 单帧 33ms
- [x] **S7.2 执行链**（2026-11-30，`v4-s7-supermode-spine`）：`core/spine.py`
  + `tests/test_spine.py` 23 条——`launch_app`（有 Activity 走 `am start -n`，只有包名走
  `monkey`）、`wait_stable`（dHash）+ `wait_page`（**再加一道“不在加载中”**，实机 5 行→38 行）、
  `tap_text`/`walk`（找不到下滚 2 屏、再滚回原处）、`go_home`（**逐次判断**，连按会退到桌面）；
  **761 tests OK**；真机首页 39 行 / 点击 (413,1347) 与 (144,815) 均准、滚一屏距离 20、
  `go_home` 只按 1 次就停在首页
- [x] **S7.3 仪表盘下钻与交接**（2026-11-30，`v4-s7-supermode-dashboard`）：
  `core/dashboard.py` + `tests/test_dashboard.py` 24 条；`core/supermode.py` 加
  `Card`/`cards`/`pick_lightest`/`quiz_page`（+11 条 `CardsTest`、4 条 `QuizPageTest`）；
  `Spine.open_app()`（启动后必须回首页）；**800 tests OK**；真机 open 42.32s 三步点击
  落 39 行任务页、三张卡读数全对、挑中「重点业务」50/65、enter 4.44s 报
  `已进入答题页：单选题 1/5`、`go_home` 按 3 次返回
- [x] **S7.4 CDP 生产化**（2026-11-30，`v4-s7-supermode-cdp`）：`tools/cdp_probe.py` →
  `core/cdp.py` 528 行（端口按 `9300 + pid % 200` 现算、`close()` 撤 `forward --remove`
  且可重复调用、断连自愈一次、`CdpError` 不 `SystemExit`、`read_quiz()` 三条出口回退
  OCR、`normalize_quiz()` 擦题干 `[题目：]` 与选项重复字母）+ `tests/test_cdp.py` 42 条；
  **842 tests OK**；真机 open 0.27s（pid 12039 → tcp:9339）、`quiz()` 66ms→8ms、
  同屏 OCR 只好 14 行且 `A．：A:3年` / `B.` / `D.D:10年` 分裂、`close()` 后
  `forward --list` 为空、回退演练 3.67s 拿到 15 行
- [x] **S7.5 UI**（2026-11-30，`v4-s7-supermode-ui`）：`params.supermode` 段（5 个受管键 +
  手写键原样带过、空链回默认三步、`split_steps` 认 8 种分隔符且不去重/截 8 步）；
  `ParamsModel` 6 属性 + 单个 `supermodeChanged` + 整段落盘；`Automation` 的
  `supermodeEnabled/Text/Hint` 与信号转发；答题页「超能模式」卡（启用开关 / 步骤链
  `TextField` +「恢复默认」/ CDP 开关 / “仅支持选择题”提示）；**869 tests OK**；
  GUI 三张实拍 `_build/quiz_supermode_{off,on,on_ink}.png`、QML 警告 0
- [x] **S7.6 编排接进 Session**（2026-12-01，`v4-s7-supermode-flow`）：`core/flow.py`（`SupermodeFlow`，
  `open` / `next_quiz` / `refresh` 三个动作）+ `tests/test_flow.py` 24 条；`Session` 注入 `flow` 与
  `_pending`（编排交回的那一屏直接当第一轮，不再重复截图 + OCR）、组结束换卡、认不出算一次重进；
  `build_session(flow_factory)` + `RunConfig.supermode` 整段快照 + `ParamsModel.supermode_config()`
  交副本；**909 tests OK**；真机从桌面**起跑**：`open` 38.67s 落 `单选题 1/5`、`next_quiz` 16.69s
  换到另一张卡、`refresh` 17.25s、`go_home` 3 次返回；真机摸出两条缺陷（空 `package` 去启动桌面、
  换卡又点回同一张）均已修在根上
- [x] **S7.7 真机整轮**（2026-12-01，`v4-s7-supermode-round`）：`_build/batch_regress.py`
  加 `--supermode`（`make_flow_factory` 与产品同一条接线，报告读 `flow.cards/refreshes`）、
  `_build/where_live.py` 现场取证；`core/flow.py` 改“先看再按、前后各判一次”
  （`_adopt_new_card`）——真机摸出“点「完成」后 App 自己跳下一张卡”这条缺陷；`tests/test_flow.py`
  加组结束页夹具与 `test_adopts_the_card_the_app_jumped_to`；**910 tests OK**；真机整轮
  `--questions 10 --supermode` 4m39s：进卡 2 张、换卡 21s、判分 10 题（8 对 2 错）、
  点击 34 次、`refreshes=0/3`
- [x] **S7.8 CDP 取题接入**（2026-12-01，`v4-s7-cdp-quiz`）：`Session._handle_question` 先
  `cdp.quiz()`（`stem` + `options[].px`），命中不 OCR/不滚动/不复制、四类失败回退
  `vision.parse_page()`；`build_session(cdp)` 按 `data_source` 造、`run()` 收尾关通道；
  `batch_regress.py --data-source {ocr,cdp}`（回退或命中不足判不通过）；
  `tests/test_session_cdp.py` 13 条 + `test_app_core` 3 条；真机摸出「答案相同 + 豆包条数
  触顶 4」这条缺陷，改成读 `data-message-id` 认新回复 + 慢回答宽限一轮（`GRACE_ROUNDS=1`）；
  **933 tests OK**；真机两轮各 10/10 判分、CDP 命中 10 / 回退 0、首题 281~297ms
  其后 0~16ms、点击 34/38 次
- [x] **S8 断线自愈**（2026-12-01，`v4-s8-reconnect`）：`core/reconnect.py`（`looks_offline`
  认六种 adb 口吻 + `Reconnector` 2s 轮询 / 15s `adb reconnect` / 超时放弃，依赖全注入）、
  `Device.offline`、`Session._handle_device_lost`（暂停 → 等 → 重建 CDP → 重截继续本题，
  `answer_ctx` 原样保留）、超能模式两处空屏先判掉线；`RunConfig.reconnect_timeout_min` +
  设置页「断线自愈」滑条（1~60 分钟）+ 状态 `PAUSED_OFFLINE` / `RECONNECTING` 与
  「正在重连 (n)」；**966 tests OK**；真机验收换了手段——`adb kill-server` 在 Windows 上
  会被客户端自动拉起（实测只是慢到 5.7s，不产生掉线窗口），改用 `adb usb` 反复重启 adbd
  （`batch_regress.py --bounce-usb`），整轮三次掉线（`paused_offline → reconnecting` ×3、
  每轮 4~5s 恢复）仍判分 6/6、导出完整
- [x] **S10 试用反馈 8 条**（2026-12-01，`v4-s10-trial-feedback`）：对照
  `screenPNG/2026.12.01-raw` 三张试用图逐条改：
  ① 预览右下角的 `other` 是**页面角色**不是机型（`hooks.FRAME_OTHER`）→
  `AdbService.get_model(serial)` 读 `ro.config.marketing_name`（HONOR V20），
  `DeviceModel` 在**刷新时**顺手取（不用先点「连接」），列表行与预览同时换成机型名，
  `Main.qml` 的 `roleNames` 把 `other` 译成「当前画面」；
  ② `StatusPill` 右侧留白 12→18（无圆点时左右各 12，纯对称）；
  ③ `ToggleRow` 行高 40/52→46/58 + 通栏浅灰虚线（4 实 4 空，`divider` 末行关掉），
  设置页「保存选项」卡片间距 4→6；
  ④ 超能模式 / CDP 默认开；答题页「前台包名」一行（手填 + 「获取当前前台」→
  `AdbService.foreground_package()` 认 `mCurrentFocus`/`mFocusedApp`），真机落盘
  `com.jnbank.jnsg`；
  ⑤ 设置页「按下面的参数固定等待」开关（**开 = 四个滑条生效**，关 = 程序自动判：
  AI 回答稳定就取 + `AUTO_AI_WAIT_S=45s` 上限、提交窗口 6s、AI 重试 30s），
  自动判定时滑条置灰并压到 0.45 透明；
  ⑥ 答题数量上限搬到答题页（内置浏览器卡与超能模式卡之间）：开超能可手动打开
  （手动值优先）、关超能自动打开并置灰；超能模式按 `sm.auto_limit()` 取
  「未答 × 1.1」，换卡重设基线；
  ⑦ `BrowserPage` 站点按钮 `RowLayout`→`Flow`，960 宽实测折两行不出框；
  ⑧ 断线自愈说明补 `width` + `WordWrap`。
  **1003 tests OK**；`check_gold` 字母 8/8、题干相似度 1.000；真机只读验收
  `MODEL=HONOR V20` / `PKG=com.jnbank.jnsg`，实拍 `_build/s10_live_win.png`、
  `_build/s10_browser_min.png`、`_build/s10_page_{device,quiz,settings}.png`。
  验收脚本踩过一个坑：`bind_models()` 的返回值不留引用，`setContextProperty` 的模型
  会被 GC，QML 里一切属性读成 `undefined`（截图全空）——脚本已改，产品侧无此问题
- [x] **S11 按清单排队刷科目**（2026-12-02，`v4-s11-subject-queue`）：对照
  `screenPNG/2026.12.02-raw` 里 59 题的那张试用图逐条查：
  ① **刷超**（50 题刷了 59 题）：根因不是 1.1 倍算错，而是**每答完一组就回列表重进同一张
  卡**——Session 的上限基线 `_limit_mark` 是 `(cards, limit)`，重进后两半都变，基线跟着
  重置，上限永远碰不到；最后是旧 `MAX_CARDS=12`（12 组 × 5 题 ≈ 59）拦下的。改成进科目
  时**冻结预算**（`flow.budget`）、`token` 只在换科目时 +1、Session 按 `(auto, token)` 双
  基线判上限，`MAX_CARDS` 12→200 只当安全阀（五个科目全刷约 60 张卡，留 3 倍余量）；
  ② **刷完一科就停**：`_limit_reached()` 不再直接 `break`，先 `_supermode_next_subject()`
  回任务列表按清单找下一个未达标科目；「组结束正好卡在上限」这条路也走同一分支；S10 的
  “手动上限优先”被人为打开时不换科目，记“已到手动上限”后收工；
  ③ **大类只要特定组合**：新增 `core/subjects.py` 与答题页「刷题科目」文本框，默认
  `[重点业务][科技法规][研发陪练](LINUX|JAVA|SQL)`——方括号是顶级卡，紧跟的圆括号只认
  那几个子科目，不写括号 = 整类，留空 = 不筛选（退回“已练习最少”）；子项**只按子科目名**
  认（真机大类名会被 OCR 切成 `?/LINUX`），`_canonical` 再把卡归到清单写的大类，同一张卡
  两种读法共用一份预算；
  ④ **真机 OCR 噪声**：`0./60题`（数字后多点）、`SQL:`（带冒号）、`已练习完成率`（两列并成
  一个框）、页面标题「我的任务」也会被当成纯标题行——前三个分别放宽正则、剥尾部符号、加
  `_summary_row`，第四个改成“纯标题行必须被下一行的汇总表头确认”；
  `Dashboard.locate()` 边翻边认（点击坐标只对当前屏有效），找不到滚回原位，最多 4 屏；
  **1061 tests OK**（1003+58）；真机只读验收：顶屏跳过两张已达标科目、下翻一屏 6 个子科目
  全带 `研发陪练/`、挑中 `研发陪练/LINUX` 预算 **66**
- [x] **S12 卡题跳科目**（2026-12-02，`v4-s12-answer-miss-skip`）：用户反馈「因为题目本身的
  问题，导致外部AI没能给出正确答案」——原先 `AI_ANSWER_MAX_MISS=3` 一到就 `stop_event.set()`
  整轮停机，一道残缺/乱码的题（题目本身有毛病、OCR 也读不出）能把一整轮拖死。改成：
  ① `_note_answer_miss()` 到次数**只报告**，收不收工交给 `_supermode_skip_subject()`——它
  原来那份“整轮停机”的判断原地保留，只加了一条“超能模式下换科目”的岔路；
  ② `flow.skip_subject()` 把当前科目记进 `spent`（与“够数”同等对待：同一科再进去还是
  同一道读不懂的题，留着只会原地空转）+ `skipped`（收尾日志「卡题跳过：X」），然后
  `_restart_queue()` 按返回 →「退出」弹窗 → 回「我的任务」→ **重新读卡重新评估**
  （每科预算仍按 `auto_limit(target, practiced)` 现算）→ 进下一个没刷够的科目；
  ③ 手动上限/经典流程没有“换科目”这回事（那是用户定的总量），照旧停机；清单里没别的
  科目可刷时收工。
  **1067 tests OK**（1061+6）；真机 `_build/s12_live/_verify_skip.py`：`研发陪练/LINUX`
  （预算 8）→ 跳过 → 重评后已达标的两科自动略过 → `研发陪练/JAVA`（token 2、预算 66）
- [x] **S12.1 卡题改为重进同一科目**（2026-12-02，`v4-s12-reroll`）：用户补充「后退一步
  再进入的原理是这样做就能重新随机题目，所以第二次进入即使是相同的科目也没问题」——
  上一拍把跳过的科目记进 `spent` 是判断错了：那不是“同一道题再看一遍”，而是**换了一屏
  题**。真机取证 `_build/s12_live/_verify_reroll.py`（连进 4 次 `研发陪练/LINUX`）拿到 4 道
  完全不同的题，证实了这一点。据此：
  ① `skip_subject()` 不再 `spent`，改 `_restart_queue(prefer=当前科目)`——退出练习页、
     回「我的任务」、重进**同一科**；`token` 与 `budget` 都不变，已答的量不会被重算；
  ② 防死循环改用 `MAX_SKIPS=3` 的**同科连跳计数**：连跳 3 次（这科到处都读不出）才记进
     `spent` 换下一个科目；`next_quiz()`（答完一组）即清零，长科目不会被偶发卡题拉黑；
  ③ `skipped` 保留为收尾日志；手动上限/经典流程仍直接停机。
  **1069 tests OK**（1067+2）；真机：LINUX 首屏「异常退出查后台进程」→ 重进「ip 替代
  ifconfig」→ 再重进「Linux 密码策略」→ 第 3 次放弃换 JAVA（token 2、预算 66）
- [x] **S13 日志改念包名**（2026-12-02，`v4-s13-package-log`）：用户反馈「打开的 app 是
  依据包名，但实际应用并不一定真的叫『数智江南』……日志打印和软件页面，不要出现类似
  『数智江南』这种写死的」——起跑那句原来念 `params.supermode.app_name`，而这个键：
  ① 界面上根本没有输入框（`QuizPage.qml` 只有步骤链/包名/科目清单三个文本框），
  ② 缺省被 `normalize_config` 写成写死的「数智江南」，换个单位/换套 App 就会念错名字。
  据此：
  ① `core/flow.py` 的 `open()` 改念包名：`超能模式：启动 App（com.jnbank.jnsg），按
     「学习强行 → 信息技术部 → 我的任务」进入答题页。`——与下面 `启动 App：monkey -p …`
     那行、以及界面“包名”输入框是同一个值；
  ② `core/supermode.py` 删掉 `DEFAULT_APP_NAME`，`normalize_config` 不再产出 `app_name`
     并 `pop` 掉老文件里的这个键（受管键六个变五个），落盘时自动消失；
  ③ 路径（步骤链 `steps`）与答题科目（`subjects`）本来就是界面文本框里的值，这次没有
     改动——起跑日志里那两句正是 `params.json` 里的 `steps` 与 `subjects`，写死的只是
     它们“清空时的默认值”。
  **1070 tests OK**（1069+1）；真机 `_build/s13_live/_verify_log.py`：起跑日志念
  `App（com.jnbank.jnsg）`，全程无「数智江南」，落到 `研发陪练/LINUX`（token 1、预算 8）
- [x] **S14 日志额外念软件名（不写死）**（2026-12-02，`v4-s14-app-name`）：用户要求
  「额外打印软件名（如果能获取到），但是不要写死」。设备侧**没有**现成名字可用：
  `dumpsys package` / `pm dump` 只给资源 id（`labelRes=0x7f120086`），连
  `dumpsys activity recents` / `dumpsys window` 里也没有解析后的标签；但这台机器的
  `/system/bin/unzip` 在，于是走资源表自己解：
  ① `pm dump <包名>` 里按 `dataDir=/data/user[ _de]/0/<包名>` 认领属于本包的
     `labelRes`（同一份 dump 里夹着 launcher 的记录，按出现次数投票取多数）；
  ② `pm path` 拿 base.apk，`exec-out unzip -p <apk> resources.arsc` 只抠 2.5MB 的
     资源表（整包上百 MB，不拉）；
  ③ `core/appname.py` 里的最小资源表解析：全局字符串表（UTF-8/UTF-16 池都认）+
     包块/类型块 + 条目值，**zh-CN 优先、其次 default**，按 id 查出「数智江南」。
  失败面全部兜住（没 unzip、split apk、表结构变了、超时 8s）→ 回空串，日志退回
  只念包名，绝不挡起跑。`flow.app_label()` 结果只算一次。
  **1083 tests OK**（1070+13；新增 `tests/test_appname.py` 12 条用自拼的
  `resources.arsc` 夹具，不依赖真机）；真机读名 1.48s，日志
  `超能模式：启动「数智江南」（com.jnbank.jnsg），按「…」进入答题页。`
  随后按用户要求用 `tools/build.py --no-clean` 出 onedir 成品（`_build/dist/大扫除小助手/`）
  供其亲手试跑。
  成品自证：`main.py --self-check` 加 `_self_check_app_name()`（连上手机先跑一遍这
  条链，打印 `[自检] App 名：数智江南（com.jnbank.jnsg）`，读不到只提示、不判失败），
  冻结版因此能证明 `core/appname.py` 与它的资源表解析确实被打进包里，不靠“应该能行”。
  两轮构建均通过（191.4s → 108.2s，目录 584.0MB / exe 7.8MB），QML 载入 +2.1s；
  试跑只需双击 `_build/dist/大扫除小助手/大扫除小助手.exe`，旁挂的 `adb/`、
  `models/rapid/`、`params.json` 都在同级目录里。
- [x] **S15 超目标的卡不再被当成没做完**（2026-12-02，`v4-s15-card-columns`）：用户反馈
  「2 次识别都是重点业务识别不出来……我用打包成品运行的，日志是 `重点业务 56 / ?`，
  所以去刷重点业务了」，而那一屏实际是 `任务目标 50 / 已练习 56 / 超目标 6 / 112.00%`。
  真机取证（`_build/s14_live/_probe_cards.py`，46HDU19821003257）把 OCR 行摊开：这张卡的
  表头被并成两格——`任务目标．已练习`（中心 x=434）与 `超目标．完成率`（x=773）。旧
  `_metric_headers` 每格只取第一个指标词，「已练习」整列就此消失：50 与 56 都被对到
  「任务目标」上、56 盖掉 50，日志写成“重点业务 56 / ?”，而 `_needs` 见“目标有、已练习空”
  就当没做完。据此：
  ① `_metric_headers` 一格里命中多个列名时按字宽把框切开（各词中心按字符占比估算）：
     50 → 任务目标、56 → 已练习、112% → 完成率；
  ② 数值行改走 `_read_metrics`：先按列对位；表头仍缺「已练习」时按 x 顺序兜底（第一格
     任务目标、第二格已练习、第三格缺口）；百分比不再要求列名是「完成率」；
  ③ `METRIC_WORDS` 补「距目标」（没做完时第三列就是它），新增 `Card.gap/over` 与
     `Card.finished`——达标三条证据：已练习≥目标 / 完成率≥100% / 超目标>0；`flow._needs`
     改用它，达标日志把依据写全。旧实现只认第一条。
  夹具顺手修正：`GroupCardsTest.lines(practiced=…)` 原来只换数字、完成率恒为 184%，
  会造出“已练习 42 却 184%”这种真机上不存在的组合；现在第三列（距目标/超目标）与完成率
  跟着 practiced 一起变。
  **1096 tests OK**（新增 `LiveCards20261202Test` 6 条复刻这一屏、`SubjectTest`
  1 条“重点业务 56/50 112% 不再被选中”）；真机 `_build/s15_live/_verify_over_target.py`：
  `读到 3 张任务卡：风险传导 20/0 0.0%；重点业务 50/56 112.0%；科技法规 50/92 184.0%`
  → 两张超标的都「已达标（…，完成率 112.0% / 184.0%），跳过」→ 进 `研发陪练/LINUX`
  （60/53，预算 8），结论通过。另按用户习惯重打 onedir 成品（`tools/build.py --no-clean`，
  116.7s / 目录 584.0MB，自检与 QML 两关均过），双击
  `_build/dist/大扫除小助手/大扫除小助手.exe` 即可复测。
- [x] **S16 DeepSeek 页面适配 + 站点按钮标“已适配/未适配”**（2026-12-03，`v4-s16-adapted-sites`）：
  用户反馈「现在适配一下 deep seek 的页面。我用打包好的程序登陆了一遍，完全走不动流程」，
  日志每题都是「内置浏览器没能发出题目：页面上找不到输入框，本题跳过」→「未读取到有效答案」
  →「本题取不到答案，退出去重进一次换题」。四层真机取证（都写在 `_build/s16_live/`）：
  ① `_probe_deepseek.py` 用登录态**副本**（原件被残留的 QtWebEngineProcess 占着 LevelDB 的
     `LOCK`，读不到 localStorage）：落点就是聊天页，31 个 localStorage 键含 `userToken`，
     证明**登录态没问题**；真正的输入框是 `<TEXTAREA placeholder="给 DeepSeek 发送消息 ">`，
     **没有 id**——仓库里的 `textarea#chat-input` 必然落空，这才是那句日志的根因；
  ② `_explore_deepseek.py` 填字前后各拍一次：发送键是 `div[role=button]` +
     `ds-button--primary`，空输入时多一个 `ds-button--disabled` 类，灌完字这个类就没了，
     原生 `click()` 就能发出去（URL 跳 `/a/chat/s/<uuid>`）；
  ③ `_reply_deepseek.py` 一开始“发得出去、读不到答案”，`body.textContent` 只有 329 字，
     连侧栏历史标题都在、唯独没有消息气泡——量到 `<TEXTAREA>` 宽只有 28px，原因是只挂
     `QWebEnginePage` 没有真实视口，DeepSeek 的消息列表按可见区域渲染；
  ④ `_view_deepseek.py` 换成 `QWebEngineView` + `resize(1280, 900)`：`.ds-markdown` 条数 1、
     内容 `B`，确认回复容器就是仓库里写的那个。
  据此：① `sites.py` 的 DeepSeek 改成 `textarea[placeholder*='DeepSeek']` → `textarea` →
     `div[contenteditable='true']`，发送键改 `div[role='button'][class*='ds-button--primary']`，
     `assistant` 保持 `.ds-markdown`，`stop` 清空——生成中与空输入框时发送键**同为** disabled
     态，拿它判“还在生成”会每题白等一轮，稳定判定交给 `_FreshProbe` 的文本 + 条数（它本来
     就把 `send_enabled` 强制成 True）；② 新增 `ADAPTED_IDS=("deepseek","doubao")` 与
     `_adapted()`，`normalize_sites` 的“默认表”与“用户覆盖”两条路都带 `adapted` 字段，
     `BrowserModel.sites` 一并透出；③ `BrowserPage.qml` 把站点按钮拆两行（同一个 `siteChip`
     Component 给两个 Repeater 复用）：已适配的在第一行、文案「已适配 X」，其余另起一行
     文案「未适配 X」并降到 0.75 透明度。
  **1107 tests OK**（新增 `AdaptedTest` 5 条、`DeepSeekSelectorTest` 5 条、`test_browser`
  1 条；`test_every_site_has_what_the_page_needs` 对 `stop` 的断言由“必须非空”改成“必须是
  列表”；`tests/browser_page_child.py` 加两个站点验两行文案，并用 `childItems()` 可视树
  捞委托——`findChildren(QObject)` 抓不到 Repeater 孵出来的对象，`tests/test_qt_pages.py`
  里记过同一条坑）。真机验收 `_build/s16_live/_accept_deepseek.py` 直接用**仓库里的选择器 +
  `pagejs`** 连发两题：第 1 题 `fill→clicked→输入框清空→2.6s 读到 B`（条数 1），第 2 题
  同样流程读到 `C`（条数 2），第二题没有被上一题的答案顶替。另按用户习惯重打 onedir 成品
  （`tools/build.py --no-clean`，122.1s / 目录 584.0MB，`--self-check` 与 QML 两关均过；
  打包前用户已关掉正在运行的旧成品，其遗留的 adb 进程按用户授权结束）。
- [x] **S17 CDP 连错 App + DeepSeek 虚拟列表**（2026-12-03，`v4-s17-cdp-socket`）：用户反馈
  「为什么连续多题都只能用 OCR」，日志每题都是「CDP 读答题页：16 ms」→「CDP 没读出答题页
  （这一屏可能不是答题页），回退 OCR 解析」，中间还夹着「没等到新回复（页面上还是上一题的
  答案），本题跳过」。真机取证（`_build/s17_live/`）定出两条互不相干的根因：
  ① `_cdp_look.py` 一帧帧摊开当前 DOM：CDP 连上的是一个「NGA 帖子页」（标题 `NGA帖子页`、
     `.card` 计数 0）。`/proc/net/unix` 里有**两条**调试 socket——目标 App（pid 28982）与
     NGA 客户端（pid 19815），后者排在后面，而 `latest_socket()` 取“最后一个”；`/proc/<pid>/
     cmdline` 一对照就清楚了。CDP 本身没坏（16ms 就是读通了别家的页面）。
     改 `Cdp(package=...)` + `pick_socket()`：按包名认领 pid（**从新到旧**扫），一条 cmdline
     都读不到才退回旧行为（老系统不许读别的 App 的 `/proc`，宁可退回也不能让 CDP 整条断掉），
     能认出别的 App 却不匹配时直接抛 `CdpError` 并列出候选；`core/app.py` 把
     `supermode.package` 交下去。
  ② `_deepseek_long.py` 连发 10 题（答案永远 B）：第 1~5 题 `count` 1→5、每轮 2.1~2.7s；
     **第 6 题起 `count` 恒 5、文本恒 B、`id` 恒空**，20s 一次变化都没有——正是
     `_FreshProbe` 判“没等到新回复”的现场。DOM 摊开看：DeepSeek 是**虚拟列表**
     （`ds-virtual-list-visible-items`），`.ds-markdown` 只留可见 5 条，编号挂在祖先
     `div[data-virtual-list-item-key]` 上（每轮 +2，且随滚动推进），消息节点自身没有
     `data-message-id`。`pagejs.probe_js` 的 `id` 于是改成：先看自身 `data-message-id`，
     没有就**往上最多 4 层**找 `data-message-id` / `data-virtual-list-item-key`——与 S7.8 给
     豆包加“认新消息编号”是同一件事，只是这次编号在祖先上。
  **1116 tests OK**（新增 9 条：`PackageSocketTest` 5（选对 App、同 App 取最新、全读不到时
  退回、只认出别的 App 时报错、不给包名保持旧行为）、`ProcessNameTest` 3、`probe_js` 祖先
  查 key 1）。真机：`_cdp_pick.py` 新逻辑选中 `webview_devtools_remote_28982`，页面是
  `#/home/dailyExercises`、`.card=1`、`quiz()` 读到「判断题 1/5 Java中一个类可以同时继承
  一个类和实现多个接口。」两个选项（56ms）；`_deepseek_long.py` 10/10 题拿到回复（第 6~10
  题全靠虚拟 key 认新消息）；`_accept_answer.py` 用**产品代码**
  `BrowserAnswerSource`（真 `core/answer/source.py` + `wait.py`）连问 6 题，6/6 答 B
  （2.0~4.9s，日志「内置浏览器提取到答案：B（等待 1.3s，稳定）」）。另重打 onedir 成品
  （`tools/build.py --no-clean`，166.3s / 目录 584.0MB，`--self-check` 9.7s 全绿与 QML
  两关均过；打包前按用户授权结束旧成品遗留的两个 adb 进程）。
- [x] **S18 组结束「再来一组」结果页的返回键会被当成“再来一组”**（2026-12-03，
  `v4-s18-result-page-return`）：用户反馈「卡住了，我看手机是在题目页面，好像是返回上一页面
  失败？」，日志是「超能模式：本组已结束。」→「本组结束，回仪表盘换一张卡。」→「按一次返回，
  离开练习页。」→「读到 0 张任务卡：无」（6 次）→「列表翻到底也没找到要刷的卡（翻了 4 屏）。」
  →「没有要刷的科目了（本次刷过：重点业务）」→「本次共完成 20 题」。真机取证
  （`_build/s18_live/`）把四种屏的返回行为逐个数了一遍：
  ① 答题页、`1/5`、`5/5` 判分页：按一次返回都直接回 `#/myTask/index`（`_back_probe.py`、
     `_group5.py`）——返回键本身没坏；
  ② 点「完成」落在 `#/home/dailyAnswerRes`（正文「本次答对题目数 / 正确率 / 用时 / 错题数 /
     积分」，下面两颗按钮「返回」「再来一组」，`detect_state=('group_end', …)`）：**这一屏的
     返回键被 H5 当成「再来一组」**，按下去 0.3s 就跳进新的一组「单选题 1/5」——用户看到
     “手机停在题目页”就是这一下（`_group_end.py`）；③ 同一屏点「返回」按钮 0.3s 到
     `#/myTask/index`、0.9s 渲染出 4 张卡（`_back_btn.py`）。旧 `_leave_quiz` 按完**不校验**
  是否真离开练习页，把新题页交回 `_turn`：`_adopt_new_card` 因时序没认出来 →
  `dashboard.locate` 在新题页上读 0 张卡、翻 4 屏 → 判“没有要刷的科目”，整轮提前收工。据此：
  ① 结果页（组结束词 + 「返回」按钮同时命中）改点页面上的「返回」，不再按返回键；
  ② 按完必须确认真的离开了练习页（不在答题页、也不在结果页）：返回键万一被当成「再来一组」
     进了新组，就再退一次，`LEAVE_TRIES=3` 次都不行才把这一屏交回 `_turn` 去列表挑卡；
  ③ 「退出」确认框只在**已经离开答题页**之后才认——答题页题干里出现过「应及时退出系统」，
     先前那句 `find_text("退出")` 会去点正文。
  **1118 tests OK**（新增 `ResultPageTest` 2 条：结果页点「返回」且不按返回键、返回键进了新组
  后自动再退一次）。真机验收 `_build/s18_live/_fix_verify.py` 走**产品代码**：`flow.open()` 进
  「重点业务」→ 答满 5 题 → 点「完成」落在结果页（`_result_page=True`、`cards=0`）→
  `flow.next_quiz()` 用时 22.9s、**返回键 0 次**、点了 `['返回', '重点业务']`，日志「这是
  「再来一组」结果页，点「返回」回列表」→「读到 4 张任务卡：…重点业务 50/25 50.0%…」→
  新卡「判断题 1/5」，五项断言全 PASS（点「返回」/ 返回键 0 次 / 真离开练习页 / 无“0 张任务卡”
  / 换到新卡），手机收尾停在 `#/myTask/index`（重点业务 25/50）。另按用户习惯重打 onedir
  成品（`tools/build.py --no-clean`，195.6s / 目录 584.0MB，`--self-check` 7.1s「结果：通过」+
  QML 载入 +2.7s；打包前按用户授权结束旧成品 pid 9360 及它带起的 3 个 adb、2 个 QtWebEngineProcess）。
- [x] **S19 任务目标那一格漏读时按完成率反推**（2026-12-03，`v4-s19-inferred-target`）：
  用户贴日志问「为什么这里写的科技法规是问号？」——那一行是 `读到 4 张任务卡：…科技法规
  ?/16 32.0%…`。`?` 不是“这一科没目标”，而是 `Card.summary()` 打的 `目标/已练习 完成率`：
  最左边那格「任务目标」这次 OCR 没认出数字（上一轮同一张卡读到的是 `50/16 32.0%`）。
  `_read_metrics()` 的“按 x 顺序补位”兜底只在 `practiced is None` 时才启动，这次 `16` 已经被
  按列对位认成「已练习」，于是 `target` 留空 → `flow._needs` 判「读不到任务目标，跳过」，
  明明还差 34 题没练，日志后面就转去刷 `研发陪练/JAVA` 了。据此：
  ① 新增 `core/supermode._infer_target()`：完成率本身就是 `已练习 / 目标`，缺目标时按
     `已练习 / 完成率` 反推（真机 16 / 32.0% = 50，与上一轮读到的目标一致）；
  ② 只在**反推值自洽**时才用：完成率 ≤ 0 或缺就不猜、取整后重算完成率与原值差 ≤ 0.05、
     目标 ≥ 已练习、第三列「距目标」在的话必须对得上（`目标 - 已练习 == 距目标`，这一路是
     独立数字，能挡住“完成率那格读花了”的情况）；推不出来就保持 `?` 并按老路跳过；
  ③ `cards()` 扫完整屏后统一补推（数值行偶尔被 OCR 拆成两行，百分比会晚一步读到），
     打 `Card.inferred` 标记，`summary()` 尾巴补「（目标反推）」，`flow._begin` 日志写
     「任务目标 50（按完成率反推）」，免得下次把反推值当成读到真值。
  **1129 tests OK**（实际新增断言 6 条：`InferredTarget20261203Test` 5 + `InferredTargetFlowTest` 1；
  `tests.test_supermode` 被 discover 与 `test_flow` 各导入一次，所以 `Ran` 涨 11 而不是 6）。
  真机验收 `_build/s19_live/_infer_verify.py` 走**产品代码**：`flow.open()` 进「科技法规」→
  `_leave_quiz()` 回列表（8.5s，4 张卡）→ 真 OCR 读到 `科技法规 50/16 32.0%`（距目标 34）→
  **只把「50」那一框从 OCR 结果里删掉**（模拟那次漏读）→ 重读得到 `50/16 32.0% （目标反推）`、
  `_needs` 不再跳过、`_begin` 日志「（按完成率反推）」、预算 38，八项断言全 PASS（读卡 / 注入 /
  反推成功 / 与真值一致 / 与完成率自洽 / 不跳卡 / 日志标来源 / 算得出预算）。金标 rapid **8/8**、
  题干相似度 **1.000**。另按用户习惯重打 onedir 成品（`tools/build.py --no-clean`，118.2s /
  目录 584.0MB，`--self-check` 6.3s「结果：通过」+ QML 载入 +2.6s；打包第一次被旧成品漏下的
  `_build/dist/.../adb/adb.exe`（pid 22924）锁住 `adb.exe` 报 `PermissionError`，按用户“现在就
  停掉这轮”的授权结束该遗留进程后重打）。
- [x] **S20 大科目汇总只有科目维度，数字不再读进任务卡**（2026-12-04，`v4-s20-aggregate-only`）：
  用户纠正「有大科目和小科目层级的，大科目完成率按『已完成小科目数 / 总科目数』算，
  已练习题目数是各小科目题目数累加，这两个数字的运算无实际意义」。真机「研发陪练」
  汇总行是 `138 / 33.33%`，按 S19 反推得 414（取整后重算完成率差 0.0033、目标 ≥ 已练习、
  三项校验全过），是**假数**；而且有一条真能把它读进上一张卡的路：`cards()` 采纳表头
  只看「`current.target is None` 且离上次表头 ≤ 300px」，真机上科技法规表头 y=2299、
  研发陪练汇总表头 y=2560（差 261），科技法规数值行一旦整行漏读，138/33.33% 就被当成
  它的数字。改法：① `core/supermode.py` 新增 `_subject_dimension(headers)`——表头只有
  「已练习 / 完成率」、没有「任务目标」也没有「距目标 / 超目标」即为科目维度；
  ② `cards()` 采纳表头前先过这道判定，是科目维度就**一个数都不读**，且若这张卡自己
  一个数都没读到就打 `Card.aggregate = True`（自己已读到数的不打，免得把 S19 该反推的
  卡一起挡掉）；③ 反推循环加 `and not card.aggregate`，`summary()` 打「（科目维度）」；
  ④ `core/flow.py:_needs` 对 aggregate 卡单独记「只有科目维度汇总（完成率 = 已完成
  小科目数 / 小科目总数），换不出题目目标，跳过。」，与「读不到任务目标」在日志里分得开。
  **1140 tests OK**（新增断言 6 条：`AggregateDimension20261204Test` 5 + 
  `AggregateDimensionFlowTest` 1；`tests.test_supermode` 被 discover 与 `test_flow`
  各导入一次，所以 `Ran` 涨 11）。真机截图离线回放 `_build/s20_live/_replay_cards.py`：
  4 张卡、数字与改前一致、汇总行仍不建卡；`_probe_java.py` 在真机列表上连读 8 屏
  （**该脚本直接 `ENGINE.ocr()`、没走产品那条 `engine_ocr`，所以没抹水印**，第 0 屏
  「重点业务」被水印数字读成 `target=57917`）；同一帧改走产品路径
  `core/vision.engine_ocr`（抹水印 + OCR）复核：`重点业务 50/50`、`科技法规 50/51`、
  `JAVA 100/38` 全部正常、水印那行也从 OCR 结果里消失，**产品侧没有这个问题**。
- [x] **S20 带代码块的题，CDP 题干只交干净原文**（2026-12-04，`v4-s20-clean-stem`）：
  用户报「CDP 和代码块逻辑冲突了，这道题有代码块的」。真机取证 `_build/s20_live/`：
  同一个题干节点 `textContent` 372 字、`innerText` 205 字、屏显 205 字——多出来的是一份
  **隐藏副本**（`pre` 后面那个 `top:-9999px` 的 `textarea`），另外还拼进了代码块右上角的
  「复制」按钮文案和语言标签 `java`（拼成 `}javapublic class Test {`）。改法：
  ① `core/cdp.py:JS_QUIZ` 不再取 `textContent`，改按节点拼——`codeText(pre)` 先取 `pre`
  相邻兄弟 `TEXTAREA` 的 `value`（页面自带的干净原文），没有就克隆 `pre`、删掉
  `button,.copy-btn,b.name,.line-numbers-rows,.hljs-pre-blank` 再取 `innerText`；
  `collect()` 递归跳过 `TEXTAREA/SCRIPT/STYLE`、`PRE` 走 `codeText`、`BR` 换行；
  `stemText()` 把 3 个以上连续换行折成 2 个；新增 `stem_raw_len` 留着观测冗余；
  ② `clean_stem()` 加三重兜底：去「复制」→ 剥粘在代码前的语言标签 → 尾部整段重复且含
  `{};()` 才砍。**1149 tests OK**（新增 `DirtyCodeStem20261204Test` 9 条，夹具 RAW 就是
  真机那 366 字原文、期望 CLEAN 190 字；`tests.test_cdp` 59 OK）。离线 QtWebEngine
  （与本项目 WebView 同一套 Chromium 内核）直接跑 `JS_QUIZ`，按真机 DOM 还原的两种形态
  （有/无 textarea）各 8 项断言 **16/16 PASS**（`_js_check.py`）。真机
  `_build/s20_live/_live_verify2.py` 走产品代码（`sm.cards()` 找卡 → 点「前往答题」→
  `Cdp.quiz()` → `normalize_quiz`），第 2 轮抓到一道带代码块的单选题（屏上有 `java` 标签
  +「复制」按钮 + 行号槽）：`stem_raw_len` 151 → 送 AI 的 `stem` 102 字，只剩题面 + 一行
  代码（去掉 49 字冗余），`_live_check2.py` 按通用口径复核 **10/10 PASS**。另按用户习惯
  重打 onedir 成品（`tools/build.py --no-clean`，166.1s / 目录 584.0MB，`--self-check`
  4.4s「结果：通过」+ QML 载入 1.41s/+2.6s）。
- [x] **S21 停止入口只留两种，停止要说清是谁停的、运行日志要落盘**（2026-12-04，
  `v4-s21-stop-source-and-runlog`）：起因是用户问「为什么只答了 10 题就结束」——
  成品目录里一个日志文件都没有，只能 PrintWindow 抓窗口才看到「收到停止指令，正在
  安全退出…」；而这句的入口有三个（窗口内 Esc / 紧急停止按钮 / keyboard 全局 Esc），
  日志里分不出来，只能逐项排除。改法：① 按用户「改成仅这两种形式」删掉全局 Esc 钩子
  ——`ui/app.py` 去掉 `_setup_global_esc`、`_release_hotkey` 与调用点，`requirements.txt`
  删 `keyboard==0.13.5`，此后停止只剩 `Main.qml` 的窗口内 Esc 与 `QuizPage.qml` 的
  紧急停止按钮（免得在别的程序里按 Esc 把答题停掉）；② `AutomationModel` 删无参
  `stop()`，只留 `@Slot(str) stopWith(source)`，日志写「收到停止指令（窗口内 Esc /
  紧急停止按钮 / 关闭程序），正在安全退出…」，关窗经 `aboutToQuit` 也带来源；
  ③ `ui/log_model.py` 增 `run_log_path()` 与 `LogModel(path=)` / `attach_file` /
  `close_file`，每行同时写 `logs/run_YYYYmmdd_HHMMSS.log`（`HH:MM:SS | 文本`、逐行
  flush、不受界面 800 行上限裁剪；写失败只降级成“只显示在界面里”），`ui/app.py`
  的 `bind_models` 新增 `log_dir`（`None` 用 `config.LOG_DIR`、空串只显示不落盘，
  测试用它免污染）。**1155 tests OK**（较 S20 的 1149 增 6 条：`LogModelTest` 落盘
  4 条 + `stopWith` 来源 2 条；`tests.test_automation` 34 OK）。QML 侧先过
  `_build/_now/_qml_probe.py`：`Automation.stopWith("QML 探针")` 可调用、`qml errors: 无`、
  `stop event set: True`。按用户习惯重打 onedir 成品（`tools/build.py --no-clean`，
  105.4s / 目录 584.0MB，`--self-check` 5.6s「结果：通过」+ QML 载入 1.38s/+2.1s）；
  成品首启即生成 `logs/run_20261204_152623.log`（首行 `>>> 日志文件：…`），日志里
  **不再有**「已启用全局 Esc 监听」——全局钩子确实没了。
- [x] **S22 简答题 / K80 插屏 / 服务端报错重试 / V4.0 发版准备**（2026-12-18，
  `v4-s22-essay-and-popup`）：
  - 简答题自动作答：`core/essay.py` 与答题/超能流程接入（简答题科目、作答、交卷）；
    `tests/test_essay.py`
  - 插屏广告关闭键漏检（K80）：`core/popup.py` 关闭键半径改按径向剖面峰值自适应，
    `core/spine.py` 处理入场/淡出动画吞点；`tests/test_popup.py`
  - 简答题服务端「服务出错，请重试」：`core/essay.py` 新增 `JS_RETRY`，`_watch` 轮询
    最多 3 次点 `.erro img` 重试并防连点，遗留报错不重答同一题
  - 移除 PaddleOCR（多次验证确认无法打包成 exe）：删 `core/ocr/paddle_engine.py`，
    `core/ocr/__init__.py` 只留 rapid（`ENGINES=("rapid",)`，旧配置
    `ocr_engine: "paddle"` 自动回落 rapid），`config.py` 清 Paddle 环境变量与
    `MODEL_DIR`，`ocr_engine.py`/`core/ocr/{base,rapid_engine}.py`/`tools/check_gold.py`
    清 Paddle 字样；`tests/test_ocr_provider.py` 删 `PaddleEngineTest` 并改断言；
    `requirements.txt` 去掉 paddle 链、补 `rapidocr-onnxruntime`/`onnxruntime`；
    `requirements-full.txt` 在干净 Python 3.9 venv 重新生成（40 项、无 paddle；旧清单
    改名 `requirements-full.v3.4.bak.txt` 留档，旧 `.venv` 改名 `.venv-v3.4-backup` 留档）
  - 发版准备：`config.APP_VERSION` → V4.0；`tools/sync_release.py` 纳入 `models/rapid`
    三个 onnx 与 `params.example.json`；发布目录新增 `params.example.json`、重写
    README V4.0、CHANGELOG 加 V4.0 节；新增 `release/notes/v4.0.0.md`；镜像仓新增
    `.github/workflows/build-exe.yml`（GitHub Actions 云构建 Windows onedir exe）
  - 验收：干净 `.venv`（Python 3.9，按新 `requirements.txt` + pyinstaller 安装）全量
    **1220 tests OK**；`check_gold.py rapid` 字母 **8/8**、题干相似度 **1.000**
- 之后：S9 打包发版（GitHub Actions 云构建 + Release 挂 zip）

### 9.3 挂账不改

- 单题 ≤1200ms：接受现状（`v4-s3-motion-cache` 的四条路已实测否证）
- AI 对银行制度细节的准确率：工具链不管；上下文方案用户已否决
- `paddle` provider：**已移除**（2026-12-18）。多次验证确认 PaddleOCR 无法打包成 exe，V4.0 起只保留 RapidOCR：`core/ocr/paddle_engine.py` 已删、`ENGINES=("rapid",)`、`requirements.txt` 去掉 paddle 链；旧 `params.json` 里的 `ocr_engine: "paddle"` 自动回落 rapid（全量 1220 tests OK，金标 rapid 8/8）
- 五选一：代码已宽容到 H（`MAX_OPTION_LETTERS`），但**还没有真机五选一页面**；遇到再补真图夹具
- Qt 首帧：S5.2 时点 1.29s（热）/ 1.58s（冷），基线（空 Window）就要 0.70s，
  组件编译与实例化再吃 0.55s；已试过删 Controls / 换 RHI 后端（无收益），
  真正的手段是 5.4 的 `Loader` 分页与 5.5 的打包复测；**现阶段不追**，但每次动界面要重记一次

### 9.4 每拍固定命令

```
.venv\Scripts\python.exe -m unittest discover -s tests
.venv\Scripts\python.exe tools\check_gold.py rapid
.venv\Scripts\python.exe tools\audit_screens.py --last 3 --report _build/audit.txt
.venv\Scripts\python.exe tools\snapshot.py v4-sN-<名字>
```

