# -*- coding: utf-8 -*-
"""OCR 引擎的统一入口：RapidOCR，懒加载 + 后台预热。

V4 起只用 RapidOCR（ONNX Runtime）：快一个量级、模型可随程序打包；
PaddleOCR 无法打成 exe，已在 V4.0 移除。旧 params.json 里写
`ocr_engine: "paddle"` 会自动回落到 rapid，不需要改旧配置。

引擎实例按名字缓存：`get_engine()` 连续调用返回同一个对象；测试调用
`reset()` 会清掉缓存（加载失败也会缓存异常，避免反复尝试拖慢流程）。

params.json 相关字段：
    "ocr_engine": "rapid"（唯一可用值；其它值一律回落到 rapid）
    "ocr_engine_options": {"use_cls": false, "upscale": 1, "model_dir": "..."}
"""

import json
import threading
import time

DEFAULT_ENGINE = "rapid"
ENGINES = ("rapid",)

_lock = threading.Lock()
_instance = None
_instance_name = None
_error = None
_ready = threading.Event()   # 加载结束（成功或失败）都会置位


def read_params():
    """读 params.json（引擎选择与选项都在这）；文件缺失或损坏返回 {}。"""
    import config
    try:
        with open(config.PARAMS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def engine_name(params=None):
    """params 里的引擎名；缺失或不认识时回落到 DEFAULT_ENGINE。"""
    params = read_params() if params is None else params
    name = str((params or {}).get("ocr_engine") or DEFAULT_ENGINE).strip().lower()
    return name if name in ENGINES else DEFAULT_ENGINE


def engine_options(params=None):
    """该引擎的构造选项（use_cls / upscale / model_dir 等），原样透传。"""
    params = read_params() if params is None else params
    options = (params or {}).get("ocr_engine_options")
    return dict(options) if isinstance(options, dict) else {}


def _builder(name):
    """取引擎构造函数；模块级 import 留在这里，避免导入期加载 OCR 包 / 模型。"""
    from core.ocr import rapid_engine
    return rapid_engine.build


def get_engine(params=None):
    """返回当前引擎实例；首次调用会一直阻塞到模型加载完毕。

    加载失败会把异常缓存下来，后续同名调用直接重抛，避免反复尝试拖慢流程。
    """
    global _instance, _instance_name, _error
    params = read_params() if params is None else params
    name = engine_name(params)
    if _instance is not None and _instance_name == name:
        return _instance
    with _lock:                       # 预热线程与工作线程可能同时首调
        if _instance is not None and _instance_name == name:
            return _instance
        if _instance_name == name and _error is not None:
            raise _error
        _instance = None              # 换引擎：只丢引用，不主动卸载旧模型
        _error = None
        _instance_name = name
        _ready.clear()
        try:
            _instance = _builder(name)(engine_options(params))
        except Exception as e:
            _error = e
            _ready.set()
            raise
        _ready.set()
        return _instance


def reset():
    """丢掉已加载的引擎（params 换引擎后的强制刷新、单元测试用）。"""
    global _instance, _instance_name, _error
    with _lock:
        _instance = None
        _instance_name = None
        _error = None
        _ready.clear()


def is_ready():
    """模型是否已加载完成且可用。"""
    return _instance is not None


def error():
    """加载失败的异常对象（未失败为 None）。"""
    return _error


def wait_ready(timeout=None):
    """等待加载结束，返回 True 表示可用。"""
    _ready.wait(timeout)
    return _instance is not None


def warm_up():
    """预加载模型，返回 (是否成功, 耗时秒, 异常对象或 None)。"""
    started = time.perf_counter()
    try:
        get_engine()
    except Exception as e:
        return False, time.perf_counter() - started, e
    return True, time.perf_counter() - started, None
