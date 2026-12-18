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
- V4.0：Qt/QML 全新界面、RapidOCR（移除 PaddleOCR）、内置浏览器 AI 答题、超能模式、断线自愈、判分导出
- V3.4：三列布局重做、四套配色、自绘圆角控件
