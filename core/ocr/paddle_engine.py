# -*- coding: utf-8 -*-
"""PaddleOCR 适配器：把 Paddle 的嵌套返回压平成 (box, (text, score))。"""

import os

_PADDLE_SUBS = ("det", "rec", "cls")


class PaddleEngine:
    """PaddleOCR 的薄包装：只压平返回结构，参数与行为保持原样。"""

    name = "paddle"

    def __init__(self, impl):
        self._impl = impl

    def ocr(self, frame, cls=False):
        raw = self._impl.ocr(frame, cls=cls)
        if not raw or not raw[0]:
            return []
        # Paddle 返回 [[box, (text, score)], ...] 再套一层列表；置信度转纯
        # float，避免 numpy 标量混进要落盘的 JSON。
        return [(line[0], (line[1][0], float(line[1][1]))) for line in raw[0]]


def model_kwargs(model_dir=None):
    """扫描随程序发布的本地模型目录；三套模型不全则回退默认缓存。"""
    if model_dir is None:
        import config
        model_dir = config.MODEL_DIR
    if not os.path.isdir(model_dir):
        return {}
    subs = {}
    for key in _PADDLE_SUBS:
        path = os.path.join(model_dir, key)
        if os.path.isdir(path):
            subs[key] = next((os.path.join(path, name)
                              for name in os.listdir(path)
                              if name.endswith("_infer")), None)
    if not all(subs.values()):
        return {}
    return {"det_model_dir": subs["det"],
            "rec_model_dir": subs["rec"],
            "cls_model_dir": subs["cls"]}


def build(options=None):
    """加载 PaddleOCR（耗时点）；首次识别时才调用，见 core.ocr.get_engine。"""
    options = dict(options or {})
    from paddleocr import PaddleOCR        # 延迟导入：真正的耗时点
    return PaddleEngine(PaddleOCR(lang=options.get("lang", "ch"),
                                  use_angle_cls=bool(options.get("use_cls", False)),
                                  show_log=False,
                                  **model_kwargs(options.get("model_dir"))))
