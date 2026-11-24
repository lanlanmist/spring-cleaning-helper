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

1. **加载**：rapid 快约 7 倍（0.4s vs 3.3s），冷启不再有 paddle 那种 3 秒级初始化。
2. **速度**：同分辨率（1080×1920，约 200 万像素）paddle ≈ 800ms、rapid(cls=False) ≈ 2200ms，
   **慢 2.7 倍**；耗时随像素近线性——1440×3200（约 460 万像素）的 5 张 `screen-*` 涨到 3.6~7.6s。
   根因是整页检测 + 整页识别，`cls` 只占约 20%。
3. **判分页质量**：10 张里 9 张答案一致；唯一差异 `005_141631` 是 paddle 整页返回 None
   （标签行重认失手），rapid 两档都直接取到 **C**——这一题 rapid 更好。
4. **答题页质量本轮无有效证据**：34 张历史图里只有 2 张被判为标准答题页并识别出 ABCD
   （`screen-1`、`20260804_105459`），其余 32 张两引擎给出的选项集合都为空，
   说明这批老图多半不是纯答题页（已作答 / 弹窗 / 其他页面），只能证明「页面结构判定一致」，
   不能证明选项文字识别质量。
5. **cls 开关**：关掉方向分类省约 20% 时间，且答案与结构判定全部无差异 → 默认 `use_cls=False`。
6. **tools 包**：`tools/` 必须保持无 `__init__.py`，否则遮蔽 paddleocr 自带 `tools` 包，
   引擎直接导入失败（本轮踩过，已回退）。连带约束：`tools/*.py` 要当脚本跑（`python tools/x.py`）
   或被测试按文件路径 `spec_from_file_location` 加载；同一进程里先 `import paddleocr` 之后
   `import tools.spike_ocr` 会解析到 paddleocr 的 `tools` 包而失败。

## 5. 这两条待补

| 待补 | 怎么补 | 判据 |
|---|---|---|
| 选项区识别质量 | 从 `screenshots/20261019_150240` 等完整流程批次取真答题页，人工金标 `{题干关键词, 选项字母集合}`，逐图比对 | 字母集合命中率 ≥ 98%、题干字符准确率 ≥ 95%；不达标先试 `ocr_upscale=2` |
| 2.7 倍耗时 | 按页面状态裁 ROI（答题页只认题干+选项区，判分页只认结果条），box 坐标按偏移还原，`quiz_parser` 不改 | 单图 ≤ 1200ms，字母命中率不降 |

## 6. 复现

```powershell
$py = "d:\Code\Python\spring-cleaning-helper\.venv\Scripts\python.exe"
& $py tools\spike_ocr.py paddle
& $py tools\spike_ocr.py rapid 1 ncls
# 两次输出的 _spike_paddle_x1.json / _spike_rapidnocl_x1.json 按 shot 名对齐比对
```

`_spike_*.json` 是临时产物，比对完即可删除；本文件的数字是它们的归档。
