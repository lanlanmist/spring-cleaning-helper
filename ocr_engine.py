"""OCR 引擎的薄壳：真正的选择逻辑在 core.ocr（V4 S3 迁移）。

单例、预热与就绪状态都在 core/ocr/__init__.py；V4.0 起只保留 RapidOCR
（PaddleOCR 无法打包成 exe，已移除）。本模块保留旧的函数名，让
vision 等调用方的 import 不用改。

`get_ocr()` 返回 core.ocr.base.OcrEngine 适配器，`.ocr(frame, cls=False)`
给的是扁平的 [(box, (text, score)), ...]。取文字请用 core.ocr.base.text_lines。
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
