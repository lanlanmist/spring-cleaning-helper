# -*- coding: utf-8 -*-
"""单元测试包（stdlib unittest，不引入新依赖）。

运行方式（在项目根目录）：
    python -m unittest discover -s tests -v

tests/fixtures/*.json 是从真实截图录下来的 OCR 结果夹具：
只存文本框与文本、期望值，不存图片，所以整套测试不需要手机、
不需要跑 OCR，秒级完成。图片路径字段只作注释用途，缺图不影响断言。

只读 fixtures/ 顶层，不递归：像 `fixtures/gold/answers.json`（3.0b 人工
金标，结构不同）这种放进子目录即可，不会被当 OCR 夹具误校验。
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "fixtures")


def load_fixtures():
    """读取全部夹具，返回按文件名排序的列表（每项多一个 name 字段）。"""
    fixtures = []
    for name in sorted(os.listdir(FIXTURE_DIR)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(FIXTURE_DIR, name), encoding="utf-8") as f:
            data = json.load(f)
        data["name"] = os.path.splitext(name)[0]
        fixtures.append(data)
    return fixtures


def lines_of(fixture):
    """夹具的 ocr_lines → [(box, text), ...]，与线上结构一致。"""
    return [(item[0], item[1]) for item in fixture["ocr_lines"]]
