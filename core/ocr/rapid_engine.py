# -*- coding: utf-8 -*-
"""RapidOCR 适配器：把 [[box, text, score], ...] 归一成 (box, (text, score))。

RapidOCR 1.x 的返回是裸三元组 [[box, text, score], ...]，兼容旧形态
[[box, (text, score)], ...]；产品侧只认 core.ocr.base 的扁平协议，差异都收在这里。

`upscale` 是 S3 实测留下的开关：整页放大 1 倍就够用（2 倍以上更慢且不稳），
默认 1 不缩放；放大后由本模块把坐标除回原图尺寸，调用方看到的仍是原图坐标。
"""

import os

MODEL_NAMES = ("ch_PP-OCRv4_det_infer.onnx",
               "ch_PP-OCRv4_rec_infer.onnx",
               "ch_ppocr_mobile_v2.0_cls_infer.onnx")


def normalize(result):
    """RapidOCR 1.4: [[box, text, score], ...]；兼容旧形态 [[box, (text, score)], ...]。"""
    lines = []
    for item in result or ():
        if len(item) >= 3 and isinstance(item[1], str):
            lines.append((item[0], (item[1], float(item[2]))))
        elif len(item) == 2 and isinstance(item[1], (list, tuple)):
            lines.append((item[0], (item[1][0], float(item[1][1]))))
    return lines


def model_paths(model_dir=None):
    """随程序发布的三个 onnx；任一缺失就返回 {}，退回 RapidOCR 自带模型。"""
    if model_dir is None:
        import config
        model_dir = os.path.join(config.BASE_DIR, "models", "rapid")
    paths = [os.path.join(model_dir, name) for name in MODEL_NAMES]
    if not all(os.path.isfile(path) for path in paths):
        return {}
    return {"det_model_path": paths[0],
            "rec_model_path": paths[1],
            "cls_model_path": paths[2]}


class RapidEngine:
    """RapidOCR 的薄包装：归一返回结构，可选放大后还原坐标。"""

    name = "rapid"

    def __init__(self, impl, upscale=1):
        self._impl = impl
        self._scale = float(upscale or 1)

    def ocr(self, frame, cls=False):        # cls 无对应实现，忽略
        image = frame
        if self._scale != 1:
            image = _resize(frame, self._scale)
        result, _elapse = self._impl(image)
        lines = normalize(result)
        if self._scale == 1:
            return lines
        inverse = 1.0 / self._scale
        return [([[p[0] * inverse, p[1] * inverse] for p in box], text)
                for box, text in lines]


def _resize(frame, scale):
    import numpy as np
    from PIL import Image

    image = Image.fromarray(frame)
    size = (int(image.size[0] * scale), int(image.size[1] * scale))
    return np.asarray(image.resize(size, Image.LANCZOS))


def impl_kwargs(options=None):
    """把 ocr_engine_options 翻成 RapidOCR 的构造参数。

    RapidOCR 按前缀把 kwargs 分发到 Det / Cls / Rec 配置段，`det_limit_side_len`
    改的就是 det 的短边下限（包内 config.yaml 默认 736 + limit_type=min）。3.3 实测
    表明 det 输入面积只由宽高比决定，这个下限是唯一能真正换速度的旋钮——所以做成
    可传参，默认不动；`limit_side_len` 为 0/None 表示沿用包内默认。
    """
    options = dict(options or {})
    # S3 结论：关掉方向分类省约 20% 时间，答案与结构判定无差异，故默认关。
    kwargs = {"use_cls": bool(options.get("use_cls", False))}
    if options.get("limit_side_len"):
        kwargs["det_limit_side_len"] = int(options["limit_side_len"])
    return kwargs


def build(options=None):
    """加载 RapidOCR（内置模型 ~15MB）。"""
    options = dict(options or {})
    kwargs = impl_kwargs(options)
    kwargs.update(model_paths(options.get("model_dir")))
    from rapidocr_onnxruntime import RapidOCR
    return RapidEngine(RapidOCR(**kwargs), upscale=options.get("upscale", 1))
