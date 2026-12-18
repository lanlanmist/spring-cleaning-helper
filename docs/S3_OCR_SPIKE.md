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

关键约束在 rapid 的预处理链上，分两级（`config.yaml` + `ch_ppocr_det/utils.py`）：

1. `Global.max_side_len=2000`：长边超过 2000 先等比压下来（`min_side_len=30` 只管极小图）；
2. `Det.limit_side_len=736` + `limit_type=min`：**只在短边小于 736 时放大，从不缩小**。

〔3.3 更正〕本节初稿写「整页 1440×3200 → 736×1635」，那是按 `limit_type=max` 推的；
实测 min 型只放大不缩小，整页是 1984×896 原样进 det。面积仍只由「预处理之后」的
宽高比决定，所以下面四条否证结论不变，但「整页贵」的原因是 2000 上限压不住 1.8M px，
不是 736 缩放。

| 图 | 原尺寸 | 预处理后 | det 实际输入 | det | rec |
|---|---|---|---|---|---|
| 整页 | 1440×3200 | 1984×896 | 1984×896（1.8M px） | 0.93s | 1.80s |
| 整页 | 437×934 | 934×437 | 1568×736（1.2M px） | 0.70s | 1.92s |
| 竖带 87 | 87×934 | 934×87 | 7904×736（5.8M px） | 3.10s | 0.32s |
| 竖带 288 | 288×3200 | 1984×64 | 22816×736（16.8M px） | 2.91s | 0.45s |

两条读法（数字出自 `_snapshots/v4-s3-bench/probe_split.txt`）：

- **整页的钱花在 rec**：det 只占 0.7~0.9s，rec 固定 1.8~1.9s（成本由文本行数 × 48px 高
  决定，与 det 分辨率无关）。单图 ≤1200ms 在 rapid 上做不到——rec 一项就超了。
- **竖带是 det 的无底洞**：87 宽的条被 det 放大到 736 宽（5.8M px）；1440 宽屏那张更狠
  ——预处理先把宽压到 64，det 再按短边 64 放大到 736，等于 22816×736（16.8M px）。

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

字母命中 5/5（金标），与 `check_gold` 的 8/8 同口径。再往下压只剩两个旋钮，3.3 都量过
了（§9）：`limit_side_len` 降档对整页是空操作、对竖带有效且金标不掉；竖带换成 rec-only
已在 S3 否定（字符漂移）。


## 9. 3.3 bench、档位曲线与纯净 venv

三条验收：解析成功率 ≥ Paddle、单题耗时不变差、纯净 venv 冒烟通过（含卸载 paddle 后能启动）。

### 9.1 双引擎基线（`tools/bench_ocr.py`）

同一份金标 9 条、同一条产品口径（全屏不够就补竖带），只换引擎，各跑三轮取稳定值：

| | paddle | rapid |
|---|---|---|
| 引擎加载 | 3.34s | **0.59s** |
| 解析成功率 | 7/8 | **8/8** |
| 平均文本行数 | 19.9 | 18.4 |
| 题干平均相似度 | 1.000 | 1.000 |
| 单题耗时（均值） | **1147ms** | 3492ms |
| 其中全屏 OCR | 1140ms | 2336ms |

三轮区间：paddle 1139~1170ms、rapid 3492~3588ms——**单题慢 3.05 倍**，但加载快
5.7 倍、金标多命中一条（多的是 overlay 页：paddle 报 ABC，rapid 报 ABCD）。

### 9.2 逐行 diff 说明什么

- **rapid 会把连写的行并成一条**：`SELECT100/4,100%4;`、`A.25,0` 在 paddle 里被切碎甚至
  丢掉，rapid 整条读出——所以 rapid 行数更少，但信息更多（选项正文能拿到）。
- **paddle 把状态栏噪声当文本**：`R1% 0 5%11 %11 78 +`、`4100`、`<` 这类图标与信号值
  被当成行，rapid 没有。
- 两边都能把题干读成 1.00 相似度，差距在选项区与代码片段（`public class A extends B`
  只有 rapid 带空格读对）。

### 9.3 det 短边档位曲线（`--rapid-limit`）

`limit_side_len` 是 3.2 认定的唯一速度旋钮，现在可通过 `ocr_engine_options.limit_side_len`
配置（`rapid_engine.impl_kwargs` 映射到 `det_limit_side_len`，默认不传即沿用包内 736）。

| limit | 解析成功率 | 单题均值 | 单题中位 | 全屏 |
|---|---|---|---|---|
| 736（包内默认） | 8/8 | 3588ms | 2350ms | 2340ms |
| 640 | 8/8 | 2483ms | 1732ms | 1591ms |
| 512 | 8/8 | 4127ms¹ | 1906ms | 2140ms |
| 448 | 8/8 | 2651ms | 1882ms | 1676ms |
| 320 | 8/8 | 2530ms | 1824ms | 1559ms |

¹ 这一档碰上机器抖动（同一页 1364ms → 4421ms），看中位不看均值。

三条结论：

1. **金标一条不掉**：320~736 全部 8/8、行数同为 18.4、题干同为 1.000——金标语料上降档
   没有代价（但只有 9 条、全是四选一，不能当成普遍结论）。
2. **对整页是空操作**：低到 448 全屏也只从 2340ms 到 1676ms，因为整页短边早就 > 736，
   det 本来就没在缩放（§8.1）。
3. **对竖带是实打实的**：补竖带页面 5343~6403ms → **3967~4538ms**（-1.3~1.9s），因为竖带
   的 det 面积全靠这个档位撑起来（5.8M → 2.2M px）。

因此 3.3 **不修改默认值**（仍 736），只把旋钮做出来并留下数字；要不要在 3.4 打包时设成
448/640，等真机跑一轮再定（风险在五选一与更小的字）。

### 9.4 纯净 venv（没有 paddle）

```powershell
$py = ".venv\Scripts\python.exe"
& $py -m venv _build\venv_pure
& _build\venv_pure\Scripts\python.exe -m pip install numpy==1.23.5 Pillow==11.3.0 `
    opencv-python-headless==4.8.0.74 onnxruntime==1.19.2 pyclipper==1.3.0.post6 `
    shapely==2.0.7 PyYAML==6.0.3 six==1.17.0 mss==10.1.0 pyautogui==0.9.54 `
    pyperclip==1.11.0 keyboard==0.13.5 openpyxl==3.1.5
& _build\venv_pure\Scripts\python.exe -m pip install --no-deps rapidocr-onnxruntime==1.4.4
```

`--no-deps` 是为了避开 pip 的依赖回溯（opencv-python 新版要 numpy≥2，会卡十几分钟）；
`cv2` 由 headless 包顶替，rapidocr 只用到 imread/resize 那几个函数。

| 验收 | 结果 |
|---|---|
| `import paddle` | **ModuleNotFoundError**；`pip list` 里也没有 paddle |
| `python tools/ocr_smoke.py` | load=2.78s、ocr=4.05s、**lines=22**、`OK` |
| `python main.py`（params 仍是 paddle） | 窗口 1.91s 建好、mainloop 正常；预热失败 `No module named 'paddleocr'` |
| `python main.py`（强制 rapid） | 窗口 0.35s 建好、预热 **0.7s 完成**、`ocr_ready=True` |

`main.py` 是无限 mainloop，自动化里判读不了，所以用 `_build/pure_app_check.py`：构造
`OCRApp`（建 UI + 加载 params + 起预热线程）、跑 9 秒自毁，把预热结果打出来。不加 `--rapid`
时它真的去读 params.json，结果就是上面第三行。

### 9.5 对账

| 验收项 | 结果 |
|---|---|
| 解析成功率 ≥ Paddle | ✅ 8/8 vs 7/8 |
| 单题耗时不变差 | ❌ **3.05 倍**（1147 → 3492ms）；降档也只能到 2.2 倍。根因是 rec 固定 1.8~1.9s（§8.1），不是没调 |
| 纯净 venv 冒烟 | ✅ paddle 真的可以不要 |
| 卸载 paddle 后 main.py 仍启动 | ✅ 启动、可交互；但 **params 与代码默认值仍是 paddle，OCR 起不来** |

最后一条已落地（3.4 前置）：`params.json` 的 `ocr_engine` 与 `core/ocr/__init__.py` 的
`DEFAULT_ENGINE` 两处同时翻成 rapid，旧 params.json 写 `paddle` 仍能显式回退（需装了 paddleocr）。
自证：默认参数下 `engine_name()` = rapid、预热 0.5s、`RapidEngine`、`ocr_ready=True`；
未知引擎名也回落到 rapid（原来回落到 paddle）。


## 10. 仍待补

| 待补 | 怎么补 | 判据 |
|---|---|---|
| 补竖带页面 ≤ 4s | 3.3 已把 det 档位做出来：`limit_side_len` 448/640 实测 **3967~4538ms**、金标不掉（§9.3），只差真机确认 | 最接近的一条：默认档下仍 5.0~8.6s（§8.4） |
| 单图 ≤ 1200ms | **已决（2026-11-25）——接受现状**：rec 固定 1.8~1.9s 属引擎成本（§8.1）；真机 10 题实测 26~32s/题，其中 15s 是固定等 AI，OCR 不是瓶颈 | 关闭，不再追 |
| 题干指标区分力 | 20 字已饱和，金标改存整段题干并按编辑距离算字符准确率 | 能区分 1 处错字 |
| 五选一真图 | 金标 9 条全是四选一，末行探针目前只有单测覆盖；待找到 A-E 真图补入 | 探针命中 E 且选项集为 ABCDE |
| 末行探针的降本 | 探针仍是 det+rec 全套（实测 475~807ms）；条带面积同样由宽高比定，rec-only 已否定 | 每页探针 ≤ 200ms 且不误报 |

## 11. 复现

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
& $py -m unittest discover -s tests -t .            # 180 tests

# 3.2 降本：四条便宜路为什么不行（§8.1），以及产品路径的实测耗时（§8.4）
& $py _build\probe_roi.py      # 整页上段比例扫描
& $py _build\probe_pad.py      # 竖带补白
& $py _build\probe_span.py     # 竖带纵向裁剪
& $py _build\probe_fold.py     # 竖带折叠
& $py _build\check_3_2.py      # 产品路径（已钉 rapid）+ 帧缓存收益

# 3.3 bench 与纯净 venv（数字见 §9）
& $py tools\bench_ocr.py --log _build\bench_base.txt --json _build\bench_base.json
& $py tools\bench_ocr.py --engines rapid --rapid-limit 736,640,512,448,320 `
    --no-diff --log _build\bench_curve2.txt --json _build\bench_curve2.json
& $py _build\probe_split.py     # det / rec 拆开计时（§8.1 的表）
& $py _build\probe_detshape.py  # det 实际吃到的形状（证明整页不缩放、竖带炸面积）

# 纯净 venv（§9.4）：建环境 → 只装 rapid 三件 → 冒烟 → 起主程序
& $py -m venv _build\venv_pure
# …pip 两条见 §9.4，然后：
& _build\venv_pure\Scripts\python.exe tools\ocr_smoke.py
& _build\venv_pure\Scripts\python.exe _build\pure_app_check.py            # 默认 params（paddle）→ 预热失败但窗口起得来
& _build\venv_pure\Scripts\python.exe _build\pure_app_check.py --rapid    # 强制 rapid → ocr_ready=True

# 3.0c onefile 冒烟（构建 + 在干净目录跑一遍）
& $py tools\build_smoke.py
```

`_spike_*.json` / `_gold_*.json` 是临时产物，比对完即可删除；本文件的数字是它们的归档。
