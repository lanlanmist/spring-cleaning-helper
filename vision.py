"""视觉识别层：截图、OCR、页面状态判定与题目解析。

只做"看图 → 得出结论"这一步，不操作设备、不碰 Tk 控件（日志除外）。
点击与流程控制分别在 automation.py / ai_bridge.py。
"""

import os
import re
import time

import numpy as np
from PIL import Image

from adb_service import AdbError
from config import ADB_TIMEOUT, WORD_LOADING
from core import band as page_band
from core import state as page_state
from core.ocr import roi
from core.ocr.base import text_lines
from image_clean import remove_watermark
from layout_profile import DEFAULT_LAYOUT
from ocr_engine import get_ocr
from quiz_parser import parse_question_page

ANSWER_BAND_SCALE_TRIES = (1, 2, 3, 6)   # 标签行重认的放大档位
FRAME_CACHE_SIZE = 4                      # 记住最近几次识别，竖带不会挤掉全屏


class VisionMixin:
    """手机截图 OCR、页面状态判定、题干与选项解析。"""

    # ------------------------------------------------------------------
    # OCR 与状态判定
    # ------------------------------------------------------------------
    def _ocr_frame(self, frame):
        """全屏 OCR（先抹除粉色水印），返回 [(box, text), ...]；失败返回 None。

        同一帧重复识别直接复用上次结果：主循环与 _wait_and_submit 都是 0.5s
        一轮的轮询，画面没变时再跑一遍只会得到同一批行（推理是确定性的），
        却要付 2s 以上。缓存按最近使用排序、只留几份，竖带与标签行这类局部
        识别不会把全屏那份挤掉。
        """
        cache = getattr(self, "_ocr_cache", None)
        if cache is None:
            cache = self._ocr_cache = []
        frame = np.ascontiguousarray(frame)
        for index, (seen, lines) in enumerate(cache):
            if seen.shape == frame.shape and np.array_equal(seen, frame):
                if index:
                    cache.insert(0, cache.pop(index))
                self._last_ocr = (0.0, True)     # 复用缓存，没花时间
                return lines
        started = time.perf_counter()
        lines = text_lines(get_ocr().ocr(remove_watermark(frame), cls=False)) or None
        # 记下本页全屏 OCR 的真实耗时，供「页面状态」那行打印（调 limit_side_len 时要看）
        self._last_ocr = ((time.perf_counter() - started) * 1000, False)
        cache.insert(0, (frame, lines))
        del cache[FRAME_CACHE_SIZE:]
        return lines

    def _ocr_note(self):
        """拼给日志的 OCR 耗时后缀；还没识别过则为空串。"""
        ms, cached = getattr(self, "_last_ocr", (None, False))
        if ms is None:
            return ""
        return "，耗时 0ms（帧缓存）" if cached else f"，耗时 {ms:.0f}ms"

    def _ocr_region(self, frame, box):
        """识别指定区域，结果按偏移还原到整帧坐标（见 core.ocr.roi）。"""
        region, offset = roi.crop(frame, box)
        if region is None:
            return []
        dx, dy = offset
        return roi.shift_lines(self._ocr_frame(region) or [], dx, dy)

    def _detect_state(self, ocr_lines, frame_h):
        """按优先级判定页面状态，返回 (state, 目标按钮中心坐标或 None)。

        判定规则已析出到 core.state.detect_state（纯函数，可离线测试），
        这里只做委托，调用点与返回值不变。
        """
        return page_state.detect_state(ocr_lines, frame_h)

    @staticmethod
    def _box_center(box):
        return page_state.box_center(box)

    @staticmethod
    def _extract_correct_answer(ocr_lines):
        """从判分页取“正确答案：X”；实现见 core.state.extract_correct_answer。"""
        return page_state.extract_correct_answer(ocr_lines)

    def _correct_answer(self, frame, ocr_lines):
        """判分页取正确答案：先用整页 OCR 结果，取不到再把标签行重认。

        实机 10 张判分页里有 1 张的答案字母（孤立一个 “C”）未被检测
        出来。把「正确答案：」连同右侧裁成一条重认：实测原尺寸就能得到
        “正确答案：C”，放大到 3–4 倍反而只有标签、6 倍又恢复——倍数
        对检测的影响不是单调的，所以按 1/2/3/6 依次试，首个取到即停。
        正常情况下整页 OCR 就成，这一段不执行。
        """
        correct = page_state.extract_correct_answer(ocr_lines)
        if correct or frame is None:
            return correct
        band = page_state.answer_label_band(ocr_lines, frame.shape[1])
        if not band:
            return None
        x0, y0 = int(band[0]), int(band[1])
        x1 = min(int(band[2]), frame.shape[1])
        y1 = min(int(band[3]), frame.shape[0])
        if x1 - x0 < 8 or y1 - y0 < 8:
            return None
        crop = Image.fromarray(frame[y0:y1, x0:x1])
        for scale in ANSWER_BAND_SCALE_TRIES:
            image = crop if scale == 1 else crop.resize(
                (crop.size[0] * scale, crop.size[1] * scale), Image.LANCZOS)
            lines = self._ocr_frame(np.array(image)) or []
            correct = page_state.extract_correct_answer(lines)
            if correct:
                self.log(f"正确答案靠标签行重认取回：{correct}（{scale}x）")
                return correct
        self.log("标签行重认后仍未认出正确答案。")
        return None

    @staticmethod
    def _normalize_answer(text):
        """答案归一化：只保留 A-H 并去重排序，用于比较两个答案。"""
        return "".join(sorted(set(re.sub(r"[^A-H]", "",
                                        (text or "").upper()))))

    @staticmethod
    def _result_fingerprint(ocr_lines, correct):
        """判分页指纹：正确答案 + 最长文本行（题干代表）。

        用于识别“点完下一题但页面没翻过去”而重复出现的同一张判分页。
        加载中遮罩会随加载完成消失，不参与指纹，避免同一题被判成两题。
        页面文本过少时指纹不可靠，返回 None 表示本轮不参与去重。
        """
        texts = [t.strip() for _, t in ocr_lines
                 if t.strip() and WORD_LOADING not in t]
        main_line = max(texts, key=len) if texts else ""
        if len(main_line) < 8:
            return None
        return f"{correct or ''}::{main_line}"

    # ------------------------------------------------------------------
    # 答题页处理
    # ------------------------------------------------------------------
    def _parse_page(self, frame, ocr_lines, frame_w, frame_h):
        """解析答题页；选项不足/不连续时改用左侧竖带 OCR 补齐槽位。

        “足不足”按题型算（判断题 2 个、其余 4 个），只看“字母连续”会放过
        被截断的 AB——3.0b 金标里 rapid 有 3 张就卡在这里提前返回，而竖带
        明明能读出 ABCD。取舍规则统一在 core.band，与 tools/replay.py 同源。

        凑满预期个数也只当“下限”：再探一眼末行下方，确认没有第五个
        （题库以后可能出五选一）。
        """
        question_text, options = parse_question_page(ocr_lines,
                                                     frame_w, frame_h)
        if page_band.options_complete(options, question_text):
            if not (page_band.needs_tail_probe(question_text)
                    and page_band.probe_tail_slot(self._ocr_frame, frame,
                                                  frame_w, frame_h, options)):
                return question_text, options
            self.log("末行下方仍有未归属的字母，重扫左侧竖带")
        slots = self._detect_slots(frame, frame_w, len(options))
        if not slots:
            return question_text, options
        self.log("左侧字母竖带检出槽位：" + ",".join(ch for ch, _ in slots))
        q_new, opts_new = parse_question_page(ocr_lines, frame_w, frame_h,
                                              slot_hint=slots)
        if page_band.prefer_new(options, opts_new):
            return q_new or question_text, opts_new
        return question_text, options

    @staticmethod
    def _letters_continuous(options):
        """选项字母是否从 A 起连续（缺字母说明有选项没识别出来）。"""
        return page_band.letters_continuous(options)

    def _detect_slots(self, frame, frame_w, known=0):
        """裁出左侧选项字母竖带单独 OCR，读出 A./B./C. 的字母列。

        字母列横向固定在屏宽 20% 上下、纵向随题长延伸；单独识别比全屏
        OCR 更稳，也能覆盖长题中被挤出屏幕的选项。只取字母与行位置，
        选项文本仍来自全屏 OCR。

        宽度不写死：先按基准宽度试，取不到连续槽位再自动加宽/收窄
        （“字母被切掉”与“正文并入竖带”两类失败各需相反方向），
        档位与取舍规则见 core.band。known 是全屏已识别的选项数，传给
        竖带判断要不要继续换档。
        """
        frame_h = frame.shape[0]

        def ocr_band(band_w):
            return self._ocr_region(frame, (0, 0, band_w, frame_h))

        slots, band_w = page_band.pick_band_slots(ocr_band, frame_w,
                                                 known=known)
        base_w = max(1, int(frame_w * DEFAULT_LAYOUT.option_band_ratio))
        if slots and band_w != base_w:
            self.log(f"左侧竖带宽度自适应：{base_w}px → {band_w}px")
        return slots

    @staticmethod
    def _question_key(question_text, option_pos):
        """同一题的识别指纹：归一化题干 + 选项字母集合。

        只用于判断“是否还是上一轮那道题”，OCR 轻微抖动不应改变结论，
        所以去掉空白与标点后截断。
        """
        norm = re.sub(r"[\s\W_]+", "", (question_text or "").upper())[:60]
        return f"{norm}|{''.join(sorted(option_pos))}"

    def _find_option_on_screen(self, letter, frame_w, frame_h):
        """当前屏 OCR 找到指定字母的选项前缀框，返回点击坐标；否则 None。"""
        _, lines = self._screenshot_ocr()
        if not lines:
            return None
        # 行首字母后可能跟 . : 、 ) 或直接结束（OCR 丢了分隔符）
        pat = re.compile(rf'^\s*{letter}\s*(?:[.。．:：、)）]|$)')
        band = frame_w * DEFAULT_LAYOUT.option_band_ratio
        cands = [box for box, text in lines if pat.match(text.strip())]
        if not cands:
            return None
        # 优先竖带内的前缀框（选项字母列）；同在竖带内取最靠上的一个，
        # 避免选项正文恰好以该字母开头时被误命中
        in_band = [box for box in cands
                   if min(p[0] for p in box) <= band]
        box = min(in_band or cands, key=lambda b: self._box_center(b)[1])
        return frame_w / 2, self._box_center(box)[1]

    def _save_result_shot(self, frame, ocr_lines):
        """判分页截图：等"加载中"字样消失后保存到本次启动的截图目录。

        提交后服务器虽已返回判分，但"加载中"遮罩可能残留一小段时间，
        此时截图会带上遮罩——轮询等待其消失（最多约 5 秒）再存图。
        """
        for _ in range(10):
            if frame is None or not any(WORD_LOADING in t
                                        for _, t in ocr_lines):
                break
            if self._interruptible_sleep(0.5):
                return
            if self.adb_lock.acquire(timeout=ADB_TIMEOUT):
                try:
                    frame = self.adb.screencap()
                except AdbError:
                    frame = None
                finally:
                    self.adb_lock.release()
            if frame is not None:
                ocr_lines = self._ocr_frame(frame) or []
        if frame is None:
            self.log("判分截图失败：截图不可用。")
            return
        name = f"{self.stats['answered']:03d}_{time.strftime('%H%M%S')}.png"
        path = os.path.join(self._shot_dir, name)
        try:
            Image.fromarray(frame).save(path)
        except (OSError, ValueError) as e:
            self.log(f"判分截图保存失败：{e}")
            return
        self.log(f"判分截图已保存：{name}")

    def _save_question_shot(self, frame):
        """题目页截图：漏字时只能拿它对真机画面定位，文件名 q 开头与判分页区分。"""
        if frame is None or not self._shot_dir:
            return
        name = f"q{self.stats['answered'] + 1:03d}_{time.strftime('%H%M%S')}.png"
        path = os.path.join(self._shot_dir, name)
        try:
            Image.fromarray(frame).save(path)
        except (OSError, ValueError) as e:
            self.log(f"题目截图保存失败：{e}")
            return
        self.log(f"题目截图已保存：{name}")

    # ------------------------------------------------------------------
    # 截图 + OCR（长题滚动采集复用）
    # ------------------------------------------------------------------
    def _screenshot_ocr(self):
        """加锁截图 + OCR，返回 (frame, [(box, text), ...])；失败为 (None, None)。"""
        if self.adb_lock.acquire(timeout=ADB_TIMEOUT):
            try:
                frame = self.adb.screencap()
            except AdbError as e:
                self.log(f"截图失败：{e}")
                frame = None
            finally:
                self.adb_lock.release()
        else:
            return None, None
        if frame is None:
            return None, None
        return frame, self._ocr_frame(frame)
