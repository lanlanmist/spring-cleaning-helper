"""OCR 引擎的薄壳：真正的选择逻辑在 core.ocr（V4 S3 迁移）。

历史上这里直接懒加载 PaddleOCR 单例；3.1 之后引擎可按 params.json 在
Paddle / Rapid 之间切换，单例、预热与就绪状态都搬到了 core/ocr/__init__.py，
本模块只保留旧的函数名，让 ocr_app / ocr_app_tk / vision 的 import 不用改。

返回值形态变了：`get_ocr()` 现在返回 core.ocr.base.OcrEngine 适配器，
`.ocr(frame, cls=False)` 给的是扁平的 [(box, (text, score)), ...]，
不再有 Paddle 那层 `result[0]` 嵌套。取文字请用 core.ocr.base.text_lines。

注意：屏蔽 Paddle 杂讯的环境变量由 config.py 在 import 时注入，
本模块先 import config（经 core.ocr 延迟导入再过一遍），顺序不能颠倒。
"""

from core import ocr as engine_pool


def get_ocr():
    """返回当前 OCR 引擎单例；首次调用会一直阻塞到模型加载完毕。

    加载失败会把异常缓存下来，后续调用直接重抛，避免反复尝试拖慢流程。
    """
    return engine_pool.get_engine()


def is_ocr_ready():
    """模型是否已加载完成且可用。"""
    return engine_pool.is_ready()


def ocr_error():
    """加载失败的异常对象（未失败为 None）。"""
    return engine_pool.error()


def wait_ocr_ready(timeout=None):
    """等待加载结束，返回 True 表示可用。"""
    return engine_pool.wait_ready(timeout)


def warm_up_ocr():
    """预加载模型，返回 (是否成功, 耗时秒, 异常对象或 None)。"""
    return engine_pool.warm_up()
