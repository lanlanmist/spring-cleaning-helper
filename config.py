import os
import sys

# --- DPI 适配 ---
# V4 S5.5b 删掉 Tk 后这里不再调 SetProcessDPIAware：Qt 自己会设 per-monitor v2，
# 先调旧 API 反而让它的 SetProcessDpiAwarenessContext 失败并刷警告。

# --- 屏蔽 Paddle 杂讯（必须在 import paddleocr 之前设置才生效） ---
# paddleocr 的导入与模型加载已移到 ocr_engine.get_ocr()（懒加载），
# 但环境变量仍需在这里、早于任何 paddleocr 导入就设好
os.environ.update({
    "FLAGS_use_onednn": "0",
    "FLAGS_enable_pir_api": "0",
    "PADDLE_DISABLE_PIR": "1",
})

# --- 基础目录：PyInstaller 冻结后锚定 exe 所在目录，源码运行时为项目目录 ---
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# --- 全局常量 ---
APP_VERSION = "大扫除小助手 V3.4"
PARAMS_FILE = os.path.join(BASE_DIR, "params.json")
ADB_DIR = os.path.join(BASE_DIR, "adb")
SHOT_DIR = os.path.join(BASE_DIR, "screenshots")
LOG_DIR = os.path.join(BASE_DIR, "logs")
# 内置 OCR 模型目录（随 exe 发布，避免目标机器联网下载）；不存在则走默认缓存
MODEL_DIR = os.path.join(BASE_DIR, "paddle_models")

# 状态机关键词（按优先级判定）
WORD_GROUP_END = "再来一组"   # 一组做完的结果页
WORD_NEXT = "下一题"          # 判分页（含答案解析）
WORD_FINISH = "完成"          # 本组最后一题判分页（替代“下一题”）
WORD_SUBMIT = "确定"          # 已选择选项后的提交按钮
WORD_CORRECT_ANSWER = "正确答案"  # 判分页答案解析中的正确答案
WORD_LOADING = "加载中"        # 判分页刚出现时残留的加载提示（截图需等它消失）
# 提交/判分页的按钮（确定 / 下一题 / 完成）固定在页面顶部四分之一内；
# 这个比例与其余布局参数一起归到 layout_profile.DEFAULT_LAYOUT
# （button_top_ratio），避免两处各写一份。

# 默认参数（毫秒）
DEFAULT_PROMPT = "请给出这道题的答案。只给出选项，不用给出解析。不需要给出任何分析过程，只给出答案选项。如果单选，给出一个大写字母选项；如果多选，选项间用逗号隔开：\n"
DEFAULT_AI_WAIT_MS = 10000     # 等待外部 AI 作答
DEFAULT_CLICK_RESPONSE_MS = 2000  # 点击按钮后等待页面响应
DEFAULT_STEP_MS = 300          # 操作间微延迟
DEFAULT_QUESTION_LIMIT = 20    # 启动后答题数量上限

# 预览设置
PREVIEW_WIDTH = 360            # 预览画布显示宽度（像素）
PREVIEW_INTERVAL = 1.0         # 预览刷新间隔（秒）
PREVIEW_INTERVAL_RUNNING = 3.0  # 自动化运行中的预览间隔，减少与截图互斥竞争
ADB_TIMEOUT = 15               # adb 命令超时（秒）
MAX_CONSECUTIVE_FAILURES = 5   # 连续识别/截图失败多少次后自动停止
MAX_PREVIEW_FAILURES = 10      # 预览连续截图失败多少次后判定设备断开
# 断线自愈（S8）：设备掉线时暂停任务等它回来，不按“失败”计数停机。
# 轮询用 `adb devices`（2s 一次），`adb reconnect` 每 15s 试一次，
# 超过 reconnect_timeout_min 分钟还没回来才真停（参数见 params.json）。
RECONNECT_POLL_S = 2.0         # 查一次“设备在不在”的间隔（秒）
RECONNECT_TRY_S = 15.0         # 两次 `adb reconnect` 之间的最小间隔（秒）
DEFAULT_RECONNECT_TIMEOUT_MIN = 10   # 等多久才放弃（分钟，界面可改）
MAX_LONG_Q_SCROLLS = 3         # 长题滚动拼接的最大滚动次数
SCROLL_SETTLE_S = 0.8          # 每次滚动后等待页面稳定的秒数
# 同一行判定（像素）：两个选项的点击坐标这么近就当成同一行。多选题里对同一行
# 点第二下等于取消选中（真机 1125 第四轮 Q1：A/B 重合在 y=752、C/D 在 y=1450，
# AI 答 ABC，点完屏幕上只剩 D）
SAME_ROW_X = 60
SAME_ROW_Y = 40

# AI 对话区自动滚动到页末（应对回答后不自动滚到页底的 AI 网页）
AI_SCROLL_CLICKS = 5           # 滚轮向下滚动次数
AI_SCROLL_UNITS = 300          # 每次滚动量（Windows 滚轮单位）
DEFAULT_SCROLL_SETTLE_MS = 1000  # 全部滚动结束后、OCR 识别前的等待（毫秒，界面可改）

# AI 答案轮询重试（固定等待期满后答案可能尚未生成，如深度检索类 AI）
AI_ANSWER_RETRY_S = 15         # 固定等待期满后，最多再轮询等待的秒数
AI_ANSWER_POLL_S = 1.5         # 两次轮询识别的间隔秒数

# --- 延时自动判定（V4 S10，params.json 的 delay_auto） ---
# 开着时不吃滑条上的四个数字，由程序按页面状态决定：
# - AI 回答：等到页面稳定就取，`AUTO_AI_WAIT_S` 只是上限（不再死等固定秒数）；
# - 点击后响应/操作间微延迟/滚动后延时：给“够用就好”的下限，下一轮本来就会
#   重新截图判断状态，死等大数字只是白等。
# 关掉就完全按参数页的四个滑条来（老口径）。
AUTO_STEP_MS = 150             # 两次点击之间的微延迟
AUTO_CLICK_RESPONSE_MS = 1000  # 点一下之后留给页面反应的时间
AUTO_SCROLL_SETTLE_MS = 800    # 滚动之后等画面停住
AUTO_SUBMIT_WAIT_S = 6.0       # 等“确定”按钮出现的轮询窗口（出现就立刻点）
AUTO_AI_WAIT_S = 45.0          # 内置浏览器：AI 回答的等待上限（稳定即返回）
AUTO_AI_RETRY_S = 30.0         # 外部 AI 窗口：轮询读答案的窗口

# 答案读不出来时的补正（真机 11-25 那道“信创/达梦”）：AI 只回一个裸字母时，
# OCR 的 det 对孤立单字符召回不稳，整页明明写着 C 也会整页漏掉（试过整页放大
# 1.5/2 倍，反而把 C 读丢，所以不走放大这条路）。改为换问法重发，要求带词头的
# “答案：C”；连续几次仍失败就停手，免得同一题把对话越堆越长。
AI_ANSWER_MAX_MISS = 3         # 同一题连续读不到答案多少次后自动停止
AI_RETRY_TIP = "请只回复一行，格式如：答案：C（多选题写成 答案：A,C）"

# --- 连接设备时可选的附加设置 ---
# 每项包含两类动作：scrcpy 命令行参数（画质/帧率/镜像行为）与 adb shell
# 设置（锁屏、亮度这类系统项，scrcpy 无法直接控制）。界面勾选后，点
# 「连接」时按顺序拼出去，不勾选就一项也不做。
SCRCPY_OPTIONS = (
    {
        "key": "stay_awake",
        "label": "禁用锁屏",
        "scrcpy": ("--stay-awake",),
        "shell": (("保持屏幕常亮(USB 连接期间不自动锁屏)",
                   ("shell", "svc", "power", "stayon", "usb")),),
    },
    {
        "key": "screen_off",
        "label": "关闭手机屏幕",
        "scrcpy": ("--turn-screen-off",),
        "shell": (),
    },
    {
        "key": "low_brightness",
        "label": "最低亮度",
        "scrcpy": (),
        "shell": (("亮度改为手动模式",
                   ("shell", "settings", "put", "system",
                    "screen_brightness_mode", "0")),
                  ("亮度调至最低",
                   ("shell", "settings", "put", "system",
                    "screen_brightness", "0"))),
    },
    {
        "key": "high_fps",
        "label": "高帧率 60fps",
        "scrcpy": ("--max-fps", "60"),
        "shell": (),
    },
    {
        "key": "high_bitrate",
        "label": "高码率 16M",
        "scrcpy": ("--video-bit-rate", "16M"),
        "shell": (),
    },
    {
        "key": "low_res",
        "label": "720p 分辨率",
        "scrcpy": ("--max-size", "720"),
        "shell": (),
    },
)
# 首次运行（参数文件里没有 scrcpy_options）时的默认勾选
DEFAULT_SCRCPY_OPTIONS = ("stay_awake", "screen_off")

# OCR 引擎：见 ocr_engine.py（懒加载单例 + 后台预热）。
# 这里只保留模型目录路径，import 本模块不再触发 20~30 秒的模型加载。
