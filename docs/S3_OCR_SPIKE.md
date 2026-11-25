# S3 0 步：Paddle vs RapidOCR 真图对比

> 时间：2026-11-24　探针：`tools/spike_ocr.py`　结论用于决定 S3 默认引擎与优化方向。
> 本文件是实测证据档案；阶段计划见 `docs/V4_PLAN.md` 的 S3 段。

## 1. 环境与安装

项目 venv（Python 3.9.13）原本只装了 `paddleocr 2.6.1.2` + `paddlepaddle`，两者加起来数百 MB，
且 PyInstaller 打包困难——这正是「换可打包 OCR」这条需求的起因。

联网安装过程中的三个坑：

| 现象 | 原因 | 处理 |
|---|---|---|
| `pip install rapidocr-onnxruntime` 600s 超时 / 卡住 | 依赖里声明 `opencv-python>=4.5.1.48`，会拉 39.5MB 的新 wheel（项目已有 headless 版） | 加 `--proxy http://127.0.0.1:1081` 后台跑，仍卡后改 `--no-deps rapidocr-onnxruntime onnxruntime` |
| `ModuleNotFoundError: No module named 'yaml'` | rapidocr 依赖 pyyaml 但 `--no-deps` 跳过了 | 单独 `pip install pyyaml` |
| `ModuleNotFoundError: No module named 'tools.infer'` → `import paddleocr` 直接崩 | 上一轮给根目录 `tools/` 加了 `__init__.py`，常规包 `tools` 遮蔽了 paddleocr 自带的同名包（`paddleocr/paddleocr.py:37 from tools.infer import predict_system`） | 删除 `tools/__init__.py`，保持**命名空间目录**；`tests/test_backfill.py` 改用 `importlib.util.spec_from_file_location` 按文件路径加载 |

最终版本：`rapidocr-onnxruntime 1.4.4`、`onnxruntime 1.19.2`、`pyyaml 6.0.3`，
复用既有 `opencv-python-headless 4.8.0.74`（**不要**再装 `opencv-python`，两个包会互相覆盖 `cv2`）。

模型不需要下载：wheel 自带 `ch_PP-OCRv4_det_infer.onnx`、`ch_PP-OCRv4_rec_infer.onnx`、
`ch_ppocr_mobile_v2.0_cls_infer.onnx`（合计约 15MB），可用 `ocr_model_dir` 拷出到 `models/rapid/`。

## 2. 取样与方法

- 判分页：`screenshots/20261124_141353/截图/*.png`（10 张，S2 真机批次）
- 答题页：`screenPNG/水印抹除测试/`（21）+ `screenPNG/截图页面测试/`（8）+ `screenPNG/screen-*.png`（5），共 34 张
- 两引擎都走 `image_clean.remove_watermark` → 同一条 `core.state.detect_state` /
  `page_state.extract_correct_answer` / `quiz_parser.parse_question_page` 后处理链
- paddle 一侧用产品同一入口 `ocr_engine.get_ocr()`，`cls=False`（生产配置）
- 计时不含读图与 `remove_watermark`，只含引擎推理

> 本归档对应 44 张取样。归档后 `tools/spike_ocr.py` 已把 `screenshots/20261019_150240`（55 张
> 完整流程真答题页）加进 `ANSWER_DIRS`，为 3.0b 金标准备，脚本默认取样变为 99 张；重跑数字会有小差异。

## 3. 结果

| 引擎 | 加载 | 44 图总耗时 | 平均 | 判分页答案与 paddle 一致 | 页面结构/选项判定一致 |
|---|---|---|---|---|---|
| paddle（cls=False） | 3.3s | 29.7s | 675ms | 10/10 | 34/34 |
| rapid（cls=True） | 0.5s | 97.3s | 2212ms | 9/10 | 34/34 |
| rapid（cls=False） | 0.4s | 77.6s | 1763ms | 9/10 | 34/34 |

逐图明细（判定一致列以 paddle 为基准）：

| 图 | 类型 | paddle ms/行 | rapid ms/行 | rapidnocl ms/行 | 一致 | 结论 |
|---|---|---|---|---|---|---|
| 001_141429.png | 判分页 | 1694 / 22 | 4155 / 21 | 4045 / 21 | 是 | 答案 B |
| 002_141500.png | 判分页 | 591 / 18 | 1714 / 16 | 1658 / 16 | 是 | 答案 B |
| 003_141530.png | 判分页 | 798 / 20 | 2325 / 17 | 2086 / 17 | 是 | 答案 C |
| 004_141601.png | 判分页 | 653 / 18 | 1747 / 16 | 1650 / 16 | 是 | 答案 A |
| 005_141631.png | 判分页 | 821 / 18 | 2282 / 17 | 2204 / 17 | **否** | paddle=None / rapid=C / rapidnocl=C |
| 006_141706.png | 判分页 | 560 / 18 | 1878 / 15 | 1777 / 15 | 是 | 答案 B |
| 007_141737.png | 判分页 | 920 / 22 | 2922 / 21 | 2840 / 21 | 是 | 答案 B |
| 008_141808.png | 判分页 | 783 / 19 | 2258 / 18 | 2183 / 18 | 是 | 答案 C |
| 009_141839.png | 判分页 | 839 / 21 | 2498 / 18 | 2536 / 18 | 是 | 答案 B |
| 010_141911.png | 判分页 | 920 / 22 | 2816 / 22 | 2729 / 22 | 是 | 答案 B |
| 20260804_104331.png | 答题页 | 994 / 10 | 1490 / 10 | 1412 / 10 | 是 | 选项 None |
| 20260804_104356.png | 答题页 | 317 / 10 | 920 / 10 | 922 / 10 | 是 | 选项 None |
| 20260804_104419.png | 答题页 | 282 / 10 | 1030 / 10 | 853 / 10 | 是 | 选项 None |
| 20260804_104446.png | 答题页 | 293 / 11 | 892 / 10 | 836 / 10 | 是 | 选项 None |
| 20260804_104512.png | 答题页 | 300 / 11 | 893 / 10 | 867 / 10 | 是 | 选项 None |
| 20260804_104535.png | 答题页 | 302 / 11 | 889 / 10 | 904 / 10 | 是 | 选项 None |
| 20260804_104601.png | 答题页 | 322 / 11 | 878 / 10 | 845 / 10 | 是 | 选项 None |
| 20260804_104627.png | 答题页 | 302 / 11 | 879 / 10 | 865 / 10 | 是 | 选项 None |
| 20260804_104651.png | 答题页 | 318 / 11 | 920 / 10 | 849 / 10 | 是 | 选项 None |
| 20260804_104716.png | 答题页 | 332 / 11 | 883 / 10 | 855 / 10 | 是 | 选项 None |
| 20260804_104740.png | 答题页 | 315 / 11 | 878 / 10 | 841 / 10 | 是 | 选项 None |
| 20260804_104803.png | 答题页 | 302 / 11 | 901 / 10 | 845 / 10 | 是 | 选项 None |
| 20260804_104831.png | 答题页 | 303 / 11 | 877 / 10 | 865 / 10 | 是 | 选项 None |
| 20260804_104855.png | 答题页 | 282 / 11 | 905 / 10 | 842 / 10 | 是 | 选项 None |
| 20260804_104919.png | 答题页 | 304 / 11 | 880 / 10 | 846 / 10 | 是 | 选项 None |
| 20260804_104946.png | 答题页 | 310 / 11 | 953 / 10 | 847 / 10 | 是 | 选项 None |
| 20260804_105010.png | 答题页 | 330 / 11 | 916 / 10 | 846 / 10 | 是 | 选项 None |
| 20260804_105033.png | 答题页 | 303 / 11 | 917 / 10 | 849 / 10 | 是 | 选项 None |
| 20260804_105101.png | 答题页 | 334 / 11 | 962 / 10 | 949 / 10 | 是 | 选项 None |
| 20260804_105125.png | 答题页 | 338 / 11 | 961 / 10 | 856 / 10 | 是 | 选项 None |
| 20260804_105459.png | 答题页 | 1087 / 14 | 2107 / 14 | 2025 / 14 | 是 | 选项 ABCD |
| 20260720_165332.png | 答题页 | 610 / 14 | 1816 / 13 | 2044 / 13 | 是 | 选项 None |
| 20260720_165444.png | 答题页 | 989 / 21 | 2661 / 21 | 2737 / 21 | 是 | 选项 None |
| 20260720_165624.png | 答题页 | 922 / 23 | 2382 / 21 | 2524 / 21 | 是 | 选项 None |
| 20260720_171641.png | 答题页 | 1235 / 24 | 2667 / 22 | 2600 / 22 | 是 | 选项 None |
| 20260720_171757.png | 答题页 | 830 / 19 | 1938 / 17 | 1837 / 17 | 是 | 选项 None |
| 20260720_171830.png | 答题页 | 815 / 17 | 2323 / 16 | 2309 / 16 | 是 | 选项 None |
| 20260720_171855.png | 答题页 | 1179 / 24 | 2934 / 23 | 2795 / 23 | 是 | 选项 None |
| 20260720_172029.png | 答题页 | 1092 / 19 | 2679 / 17 | 2390 / 17 | 是 | 选项 None |
| screen-1.png | 答题页 | 1271 / 16 | 7303 / 15 | 2464 / 15 | 是 | 选项 ABCD |
| screen-2.png | 答题页 | 854 / 16 | 6350 / 15 | 2080 / 15 | 是 | 选项 None |
| screen-3.png | 答题页 | 1009 / 21 | 7553 / 22 | 2591 / 22 | 是 | 选项 None |
| screen-4.png | 答题页 | 456 / 10 | 3573 / 10 | 1238 / 11 | 是 | 选项 None |
| screen-5.png | 答题页 | 1901 / 31 | 7627 / 32 | 6422 / 33 | 是 | 选项 None |

## 4. 结论

1. **冷启**：`import` + 构造 ≈ 0.9s（rapid）vs ≈ 3.7s（paddle），但真正决定首次响应的
   是「到第一张图结果」的墙钟时间：**rapid ≈ 4.3s（0.4+0.5+3.8）、paddle ≈ 10s
   （3.7+6.3）**，仍是 rapid 快约 2.3 倍。早先写的「快 7 倍」只算了构造函数，口径不对。
   （paddle 首次 `get_ocr()` 曾录到 24s，那是冷磁盘缓存一次性代价，复测 3.7s。）
2. **速度**：同分辨率（1080×1920，约 200 万像素）稳态 paddle ≈ 660ms、rapid(cls=False)
   ≈ 2280ms，**慢约 3.4 倍**（不是 2.7 倍）；耗时随像素近线性——1440×3200（约 460 万像素）
   的 5 张 `screen-*` 涨到 3.6~7.6s。根因是整页检测 + 整页识别，`cls` 只占约 20%。
3. **判分页质量**：10 张里 9 张答案一致；唯一差异 `005_141631` 是 paddle 整页返回 None
   （标签行重认失手），rapid 两档都直接取到 **C**——这一题 rapid 更好。
4. **答题页质量本轮无有效证据**：34 张历史图里只有 2 张被判为标准答题页并识别出 ABCD
   （`screen-1`、`20260804_105459`），其余 32 张两引擎给出的选项集合都为空，
   说明这批老图多半不是纯答题页（已作答 / 弹窗 / 其他页面），只能证明「页面结构判定一致」，
   不能证明选项文字识别质量。该缺口已由下面 §5 的 9 条人工金标补上。
5. **cls 开关**：关掉方向分类省约 20% 时间，且答案与结构判定全部无差异 → 默认 `use_cls=False`。
6. **tools 包**：`tools/` 必须保持无 `__init__.py`，否则遮蔽 paddleocr 自带 `tools` 包，
   引擎直接导入失败（本轮踩过，已回退）。连带约束：`tools/*.py` 要当脚本跑（`python tools/x.py`）
   或被测试按文件路径 `spec_from_file_location` 加载；同一进程里先 `import paddleocr` 之后
   `import tools.spike_ocr` 会解析到 paddleocr 的 `tools` 包而失败。

## 5. 3.0b 答题页金标对照

### 取样

`screenPNG/`（52 张）里人工筛出 13 张标准答题页，再逐张看图剔除「被弹窗遮挡 /
只露一个选项 / 不是答题页」，最终 9 条金标写进 `tests/fixtures/gold/answers.json`：
8 条计分 + 1 条 `partial`（超长 SQL 题，需滚动，只露 A）。核对工具 `tools/check_gold.py`。

> 金标放 `tests/fixtures/gold/answers.json`（子目录）：`tests.load_fixtures()` 只读 `fixtures/`
> 顶层，放进子目录就不会被当成 OCR 夹具校验（结构不同，直接放顶层会让夹具自检报错）。

> 计划里原想从 `screenshots/20261019_150240` / `20261020_145739`（各 55 张）取真答题页，
> 实测 **110/110 全是判分页**——`screenshots/` 只存判分页，答题页素材只能从 `screenPNG/` 找。

### 指标

- `letters`：端到端拿到的选项字母集合是否等于金标（OCR + 竖带槽位的合成结果）
- `q_head`：题干前 20 字与金标的字符相似度（去标点空格后 difflib，在题干里**滑窗**取最大）

### 结果（`python tools/check_gold.py <engine> --mode <mode>`）

| 口径 | rapid | paddle | 说明 |
|---|---|---|---|
| `full` 只跑全屏解析 | 5/8 | 6/8 | 旧口径，不含竖带补位 |
| `vision`（补丁前） | 6/8 | 6/8 | 字母连续且≥2 个就提前返回 |
| `auto`（即补丁后的 `vision`） | **8/8** | 7/8 | 按题型比数量：不足 4 个就补竖带，取更优解 |
| `band` 无条件信任竖带 | 7/8 | 7/8 | 过于激进，会丢掉全屏本来对的字母 |

题干相似度四个口径、两个引擎**全部 1.000**——20 字指标在这批图上已饱和，
能得到的唯一结论是「题干文本两边都识别正确，差异不在 OCR 文本上」。

### 逐条 MISS（补丁前）

| 图 | 金标 | rapid | paddle | 根因 |
|---|---|---|---|---|
| `snipaste-class-4of5`（421×938） | ABCD | AB | ABCD | 全屏 OCR 得到 `A.`/`B.`，`C` 整体漏识、`D` 是裸字母（无标点，不匹配 `OPTION_PREFIX_RE`）；竖带能读到 ABCD |
| `risk-1of5`（437×934） | ABCD | AB | ABC | 同上，选项正文本身以 `A:`/`B:`/`C:` 开头，与左侧标记同框 |
| `risk-1of5-overlay` | ABCD | A | AB | 截图带绿色 ROI 叠加 |
| `screen-5-sql-long` | A | 空→A | 空→A | 超长题需滚动，`partial` 不计分 |

**结论：缺口不在 OCR，在槽位门槛。** 证据：竖带单独 OCR 在 `risk-1of5`、
`snipaste-class-4of5` 上两个引擎都能稳定读出 `A,B,C,D`（0.2/0.26/0.14 三档全中），
但 `VisionMixin._parse_page` 的全屏解析先返回了 `AB`——`AB` 满足「从 A 起连续」
就提前 return，竖带根本没被调用。所以要改的是**何时调用竖带**，不是换引擎。

3.2 采纳 `auto` 规则（全屏不足 4 个字母才跑竖带，取更优解），已在 S3 尾段落地，
见下节。

### 门槛补丁（3.2 第一刀，已合入）

`VisionMixin._parse_page` 的提前返回条件从「字母连续且 ≥2」改成「按题型比数量」：
判断题 2 个、其余 4 个，不够就裁竖带重解一次再取更优。规则下沉到 `core.band`
（`expected_slots` / `options_complete` / `prefer_new`），`tools/replay.py`、
`tools/check_gold.py` 与 App 共用同一份，避免测量工具和产品再次脱钩。
`check_gold.py` 的 `auto` 口径因此并入 `vision`（`--mode auto` 已移除）。

补丁后实测（`--mode vision`，即 App 真实路径）：

| 引擎 | 补丁前 | 补丁后 | 走竖带的图 |
|---|---|---|---|
| rapid | 6/8 | **8/8** | snipaste-class-4of5 / risk-1of5 / risk-1of5-overlay |
| paddle | 6/8 | 7/8 | risk-1of5 / risk-1of5-overlay（后者仍只到 ABC） |

判断题不会因此多跑一次竖带（`expected_slots` 判 2）；四选一页面上全屏拿齐 4 个
就直接返回，正常页面零额外开销。剩下的只有一个问题：需要补竖带的页面 rapid
7.4~8.5s、超长题 20s（paddle 同场景 0.9~4.5s），这是 3.2 剩下的一半工作 —— 给竖带
直读降本（降分辨率 / 只跑字母区 / 复用全屏行的几何）。

### 末行探针（3.2 第二刀，已合入）

上面那道门槛只保证「不少于 4 个」。题库以后若出五选一，「ABCD 全连续」会被当成
“齐了”，E 就永远进不了选项。要宽容就得能看出“下面还有一行”，而这件事没有任何
便宜的可观测信号：

- **数已有字母**看不出来——整行漏识不留痕迹（3.0b 的 C 就是这样）；
- **像素密度**也不行：实测深色主题页（`Snipaste_2026-08-04_21-46-33`）整条竖带
  暗像素占比 44%，浅色页的真字母行只有 0.3%，两者根本对不上；
- **rec-only**（`use_det=False`）虽然只要 13ms，但空白条带也会吐 “可”/“L”
  且分数（0.25~0.40）与真字母（0.37）重叠，拿它当判据等于抽签。

所以只能再认一次，但只认很小一块（`core.band.probe_tail_slot`）：

| 项 | 取值 |
|---|---|
| 位置 | 末行 + 0.5 行距起，取一行高（`next_slot_span`） |
| 宽度 | 竖带基准档（`band_widths(frame_w)[0]`） |
| 判据 | 读到**已有字母之外**的字母才算“还有”；条带盖住末行只会读到自己，不误报 |
| 命中后 | 重跑整条竖带（即上一道门槛的路径），否则收工 |
| 跳过 | 判断题（`needs_tail_probe`：题库里恒为两项） |

成本（金标 9 条，中位 3 次）：

| 引擎 | 每页探针 | 9 条合计 |
|---|---|---|
| rapid | 654~807ms | 5.1s / 7 页 |
| paddle | 18~60ms | 254ms / 7 页 |

rapid 这 ~720ms 是 det 对小图仍按长边缩放带来的固定开销，与图大小无关。准确性上
没有任何新误报：9 条里只有 4 条探出“下方还有字母”（其中 3 条正是竖带补位的触发页），
端到端字母命中与分支均不变（rapid 8/8、paddle 7/8）。这 720ms 留给 3.2 的 ROI /
竖带降本一起摊（那一步本来就要把整页 3s 压到 1.2s）。

## 6. 3.0c onefile 单文件打包（功能点 2 的硬验收）

用 `tools/build_smoke.py`（PyInstaller 打包 `tools/ocr_smoke.py`）验证「换引擎后单文件能不能跑」：

| 项 | 实测 | 预期 |
|---|---|---|
| 构建耗时 | 38.1s | — |
| 产物体积 | 85.9MB | < 100MB ✓ |
| 退出码 | 0 | 0 ✓ |
| 引擎版本（frozen 内） | `rapidocr-onnxruntime 1.4.4` | 可读 ✓ |
| 推理 | `load=0.70s ocr=4.10s lines=22` | 出文本 ✓ |
| 冷启墙钟（含 onefile 解包） | 7.2s | < 15s ✓ |
| 干净目录残留 | 无 | 无 ✓ |

要点：

- **paddle 时代「打包出来跑不起来」的问题在 rapid 下不复现**，onefile 可以走。
- 模型和样图用 `--add-data` 收进包，运行时走 `sys._MEIPASS/models/rapid`；
  `--add-data` **保留原文件名**，所以样图按「目录里第一张 png」取，不能写死名字。
- 必须加 `--copy-metadata rapidocr-onnxruntime onnxruntime`，否则
  `importlib.metadata.version()` 在 frozen 里拿不到版本（显示 `unknown`）。
- 排除项：`paddle/paddleocr/paddlepaddle/torch/matplotlib/pandas/scipy/PySide6/PyQt5/tkinter/IPython`。
- 踩坑：管道下 Python 与 exe 都用 GBK 写 stdout，中文变 `\ufffd` 并抛 `UnicodeEncodeError`
  → `tools/*.py` 统一 `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`。
- 双击运行会立刻关窗看不到结果，所以 frozen 且 `isatty()` 时暂停；自动化运行时设
  `OCR_SMOKE_NO_PAUSE=1` 跳过。

正式的全应用打包仍归 S9，以本脚本为基线扩到整个应用。

## 7. 3.1 provider 落地（core/ocr，已合入）

目标：把“到底用哪个 OCR”从散落各处的适配代码收成一个可切换的 provider，产品与测量
工具走同一条路径——否则 3.2 的提速与 3.3 的 bench 量到的不是用户在跑的东西。

| 文件 | 职责 |
|---|---|
| `core/ocr/base.py` | 协议 `OcrEngine.ocr(frame, cls=False) -> [(box, (text, score)), ...]`；`text_lines()` 统一取 `(box, text)` |
| `core/ocr/paddle_engine.py` | 压平 Paddle 的 `result[0]` 嵌套；扫描 `paddle_models/{det,rec,cls}` |
| `core/ocr/rapid_engine.py` | 归一 `[[box, text, score]]`；`upscale` 放大后把坐标除回来；扫 `models/rapid` 三个 onnx |
| `core/ocr/__init__.py` | `get_engine(params)` 选引擎 + 单例 + 失败缓存；`reset` / `is_ready` / `error` / `wait_ready` / `warm_up` |
| `ocr_engine.py` | 薄壳，旧函数名转发；`ocr_app` / `automation` / `vision` 不用改 import |

取舍记录：

- **协议取扁平结构**，不照搬 Paddle 的嵌套：`vision`、`ai_bridge`、`tools` 五处消费点原来
  各自写 `result[0]` + `line[1][0]`，现在统一成 `text_lines()` 一处
- **引擎选择进 params**（`ocr_engine` + `ocr_engine_options`），默认仍是 `paddle`；
  `ocr_app._write_params` 改成 merge 原文件——否则界面保存一次就把这两个手动加的键抹掉
- **切引擎不卸载旧模型**：只丢引用，避免和正在跑的识别抢线程/显存；`reset()` 留给测试

验收（2026-11-25）：

- `139 tests OK`（120 + 19，新增 `tests/test_ocr_provider.py`，全用假 impl / 假 builder）
- 金标 `--mode vision`：rapid **8/8**、paddle **7/8**；`--mode full`：rapid **5/8**
  ——与两刀补丁后的数字逐条一致（连 `band:84` / `band:87` 分支都一致），说明抽 provider
  没有改变识别质量
- `params.ocr_engine` 双向实跑：`rapid` 加载 0.5s、识别 22 行；`paddle` 加载 20.2s、22 行
- `tools/replay.py --shot screenPNG/screen-1.png` 仍 ABCD；`tools/spike_ocr.py rapid 1 ncls` 正常

残留：默认值仍留 `paddle`，翻默认留到 3.4 打包；`ocr_engine_options` 暂无界面入口，
手改 params.json 后重启生效。

## 8. 3.2 降本：实测否证与两步落地

目标两条：补竖带页面 ≤ 4s、单图 ≤ 1200ms。先说结论：**两条都没达到，且不是没试**。
四条便宜路都被实测否掉，真正有效的两处是“少跑一次”而不是“缩小一次”。

### 8.1 为什么“裁小一点”不管用

关键约束：rapid 的 det 是 `limit_side_len=736`、`limit_type=min`，也就是**把短边缩到 736**。
所以 det 实际处理的面积 = `736 × (736·h/w)`——**只由宽高比决定，与绝对尺寸无关**。

| 图 | 尺寸 | h/w | det 实际输入 | 耗时 |
|---|---|---|---|---|
| 整页 | 1440×3200 | 0.45 | 736×1635 | 2.4~2.8s |
| 竖带 | 87×934 | 10.7 | 736×7900 | 3.3~3.7s |
| 竖带 | 288×3200 | 11.1 | 736×8178 | 4.4~5.1s |

由此四条路全部不成立：

| 尝试 | 实测 | 否决理由 |
|---|---|---|
| 只识别上段 80% / 70% / 62% / 55% | 判分页答案 10/10 → **6/10 → 1/10 → 1/10 → 0/10**；裁 45% 高度只省 18% | 正确答案在页面下部；裁掉的多少是空白行，rec 本来就不做 |
| 竖带补白到 240/480/960 | 时间 3.5s → 0.8s，但槽位 ABCD → **ABD / AB / BD** | 补白改了 det 的有效分辨率，小字母在 `box_thresh` 边界上丢框 |
| 竖带纵向裁剪（行投影） | 内容段 0~938 / 52~2725，只省 11~1265ms | 竖带里几乎每行都有墨（正文左边缘），没有空白可裁 |
| 竖带折叠（多段横排成方块） | 段高 96 时 risk-1of5 得 ABCD，但 snipaste 得 **DAB**、长题得空 | 段边界会切断文字行，段高没有对所有版面都安全的值 |

### 8.2 真正省下来的两处

1. **竖带多档短路**（`core.band.pick_band_slots(..., known=)`）：超长题 1440×3200 上全屏 0 个
   选项、竖带三档都只读到 A，却把三档跑满共 10.8s。`known`（全屏已识别选项数）为 0 且竖带
   也只读到 1 个槽位时提前收手——滚动后的下一帧本来就会重来。
   金标该页 **17934ms → 8716ms**（check_gold）/ **8634ms**（产品路径）。
2. **帧级 OCR 缓存**（`vision._ocr_frame`）：主循环与 `_wait_and_submit` 都是 0.5s 一轮，
   画面没变时再识别一遍只会得到同一批行（推理是确定性的）却要付 2s。按「最近使用」缓存
   4 份，竖带/标签行这类局部识别不会挤掉全屏那份。实测同一帧 **1419ms → 17.3ms**。

### 8.3 `core/ocr/roi.py` 的定位

原计划是“按页面状态定 ROI”。实测否证后改为**区域识别的公共入口**：`crop` / `shift_lines` /
`ocr_region`，保证“裁完把偏移加回去”这一件容易忘的事只写一次。当前消费者是竖带
（`vision._detect_slots`）与将来的结果条；`quiz_parser` 与 `core.state` 零改动。

### 8.4 现在的数

| 页面 | 全屏 | 解析（含竖带/探针） | 合计 |
|---|---|---|---|
| screen-1（1440×3200，全屏够用） | 2365ms | 416ms | 2781ms |
| snipaste-class-4of5（421×938，补竖带） | 1904ms | 3604ms | 5509ms |
| risk-1of5（437×934，补竖带） | 2748ms | 3397ms | 6145ms |
| risk-1of5-overlay（补竖带） | 2458ms | 2500ms | 4957ms |
| screen-5-sql-long（1440×3200，超长题） | 4799ms | 3835ms | 8634ms |

字母命中 5/5（金标），与 `check_gold` 的 8/8 同口径。要再往下压只能动引擎：
降 `limit_side_len` 会丢小字，竖带换成 rec-only 已在 S3 否定（字符漂移）。


## 9. 仍待补

| 待补 | 怎么补 | 判据 |
|---|---|---|
| 补竖带页面 ≤ 4s | 竖带 det 的输入面积由宽高比定（§8.1），只剩减少调用次数一条路：长题模式下先滚动再补字母 | 实测 5.0~8.6s（§8.4） |
| 单图 ≤ 1200ms | 只能换更小的 det `limit_side_len`，代价是小字号召回 | 未达成：全屏固定 2.4~2.8s |
| 题干指标区分力 | 20 字已饱和，金标改存整段题干并按编辑距离算字符准确率 | 能区分 1 处错字 |
| 五选一真图 | 金标 9 条全是四选一，末行探针目前只有单测覆盖；待找到 A-E 真图补入 | 探针命中 E 且选项集为 ABCDE |
| 末行探针的降本 | 探针仍是 det+rec 全套（实测 475~807ms）；条带面积同样由宽高比定，rec-only 已否定 | 每页探针 ≤ 200ms 且不误报 |

## 10. 复现

```powershell
$py = "d:\Code\Python\spring-cleaning-helper\.venv\Scripts\python.exe"
& $py tools\spike_ocr.py paddle
& $py tools\spike_ocr.py rapid 1 ncls
# 两次输出的 _spike_paddle_x1.json / _spike_rapidnocl_x1.json 按 shot 名对齐比对

# 3.0b 金标（带比对口径）
& $py tools\check_gold.py rapid                 # 产品路径（= 补丁后的 vision）
& $py tools\check_gold.py rapid --mode full     # 旧口径：只看全屏
& $py tools\check_gold.py rapid --mode band     # 激进对照：无条件信竖带
& $py tools\check_gold.py paddle --mode full

# 3.1 切引擎验收（params.json 里改 ocr_engine，跑 _build\check_switch.py）
& $py -m unittest discover -s tests -t .            # 160 tests

# 3.2 降本：四条便宜路为什么不行（§8.1），以及产品路径的实测耗时（§8.4）
& $py _build\probe_roi.py      # 整页上段比例扫描
& $py _build\probe_pad.py      # 竖带补白
& $py _build\probe_span.py     # 竖带纵向裁剪
& $py _build\probe_fold.py     # 竖带折叠
& $py _build\check_3_2.py      # 产品路径（已钉 rapid）+ 帧缓存收益

# 3.0c onefile 冒烟（构建 + 在干净目录跑一遍）
& $py tools\build_smoke.py
```

`_spike_*.json` / `_gold_*.json` 是临时产物，比对完即可删除；本文件的数字是它们的归档。
