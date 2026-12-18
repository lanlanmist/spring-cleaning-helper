"""判分结果导出：一个任务一个目录，markdown 供细看、xlsx 供扫读。

目录与文件规则（详见 docs/V4_PLAN.md 的 S2 段）：

- 目录由调用方在「点击开始」那一刻创建并保留到任务结束；暂停 / 断线重连
  继续写同一个目录，不新建。
- markdown 每题立即追加，进程崩溃也只丢最后一题。
- xlsx 每次 add 后整表原子重写（几十行几十毫秒），保证与 markdown 一致；
  主文件被 Excel 占用时降级写到固定的备用文件名，释放后恢复。
- 两个文件都在第一题落笔时才出现；整批 0 题时由调用方删除空目录。

表头只留复习要用的列：序号 / 时间 / 题型 / 题干 / 答案内容 / 正确选项。
「答案内容」把答案字母对应的选项正文展开（如「B」→「错误」），扫一眼就懂；
后一列「正确选项」是字母本身（如「B」），需要回查选项时用。选项全表只写进
markdown —— 光看「正确答案 A,C」而没有选项内容，复习时无法理解答案。
"""

import os
import re
import time

MD_NAME = "题目与答案.md"
XLSX_NAME = "题目与答案.xlsx"
XLSX_BUSY_NAME = "题目与答案_占用中.xlsx"
HEADERS = ("序号", "时间", "题型", "题干", "答案内容", "正确选项")
COL_WIDTHS = (6, 10, 10, 80, 36, 14)
MAX_CELL_CHARS = 32000      # Excel 单元格上限 32767 字符，留余量
MISSING_QUESTION = "（未采集到答题页内容）"
MISSING_CORRECT = "（未识别到正确答案）"
MISSING_OPTION = "（未识别到选项文本）"
CONTENT_SEPARATOR = "；"   # 多选题多个答案正文之间的分隔

# 题干开头的题型标签：「[多选题]」「【判断题】」；白名单限定，避免把
# 「[1] 下列…」这类题号当成题型。
_QTYPE_RE = re.compile(
    r"^\s*[\[【]\s*((?:单选|多选|判断|填空|问答|不定项)[^\]】]{0,4}?)\s*[\]】]\s*")


def split_question(text):
    """把题干开头的题型标签拆出来，返回 (题型, 正文)；无标签时题型为空串。"""
    text = (text or "").strip()
    match = _QTYPE_RE.match(text)
    if not match:
        return "", text
    return match.group(1), text[match.end():].strip()


def answer_content(record):
    """正确答案对应的选项正文：答 B → 「错误」；多选按字母用「；」拼接。

    选项文本来自答题页采集，答完判分页才有答案，所以只能在落盘时拼。
    答案为空时返回空串（与「正确选项」列保持一致）。
    """
    letters = re.sub(r"[^A-H]", "", (record.get("correct") or "").upper())
    if not letters:
        return ""
    options = record.get("options") or {}
    parts = []
    for letter in letters:
        text = (options.get(letter) or "").strip()
        parts.append(text or MISSING_OPTION)
    return CONTENT_SEPARATOR.join(parts)


class SessionExporter:
    """把每题记录写进一个任务目录。

    非线程安全：只在自动化工作线程里创建与调用，UI 线程不碰。
    """

    def __init__(self, run_dir, on_warn=None):
        self.run_dir = run_dir
        self.md_path = os.path.join(run_dir, MD_NAME)
        self.xlsx_path = os.path.join(run_dir, XLSX_NAME)
        self.records = []
        self._warn = on_warn or (lambda msg: None)
        self._xlsx_blocked = False       # 主文件被占用后改走备用名
        self._missing_warned = False     # openpyxl 缺失只提示一次

    @property
    def count(self):
        return len(self.records)

    def add(self, record):
        """写入一题，返回当前题数。markdown 立即落盘，xlsx 整表重写。"""
        record = dict(record)
        record.setdefault("index", len(self.records) + 1)
        record.setdefault("time", time.strftime("%H:%M:%S"))
        record.setdefault("correct", "")
        self.records.append(record)
        self._append_md(record)
        self._write_xlsx()
        return len(self.records)

    def finalize(self):
        """任务结束：补写一次 xlsx（markdown 已逐题落盘），返回题数。"""
        if self.records:
            self._write_xlsx()
        return len(self.records)

    def rewrite(self, records, created=None):
        """用给定记录整体重写 md 与 xlsx（回填 / 修复历史批次用）。

        created 传原任务目录的创建时间，避免回填时表头被改成当前时间。
        空列表不落盘，与 add 的行为一致。
        """
        cleaned = []
        for position, record in enumerate(records, start=1):
            item = dict(record)
            item.setdefault("index", position)
            item.setdefault("time", "")
            item.setdefault("correct", "")
            cleaned.append(item)
        self.records = cleaned
        if cleaned:
            self._rewrite_md(created)
            self._write_xlsx()
        return len(cleaned)

    # ------------------------------------------------------------------
    # markdown
    # ------------------------------------------------------------------
    def _md_header(self, created=None):
        name = os.path.basename(os.path.normpath(self.run_dir))
        return ["# 题目与答案", "",
                f"- 目录：{name}",
                f"- 创建：{created or time.strftime('%Y-%m-%d %H:%M:%S')}", ""]

    @staticmethod
    def _record_lines(record):
        """一题在 markdown 里的整块内容（含末尾空行）。"""
        lines = [f"## {record['index']}. {record.get('qtype') or '题目'}"
                 f"  {record.get('time', '')}", "",
                 record.get("question") or MISSING_QUESTION]
        options = record.get("options") or {}
        if options:
            lines.append("")
            for letter in sorted(options):
                lines.append(f"- {letter}. {options[letter] or '（未识别到文本）'}")
        lines.append("")
        # 简答题（S22）：App 不给官方答案，记录里只有我方作答的文本
        if record.get("answer"):
            lines.append(f"**作答：{record['answer']}**")
        else:
            lines.append(f"**正确答案：{record.get('correct') or MISSING_CORRECT}**")
        lines.append("")
        return lines

    def _append_md(self, record):
        lines = [] if os.path.isfile(self.md_path) else self._md_header()
        lines += self._record_lines(record)
        try:
            os.makedirs(self.run_dir, exist_ok=True)
            with open(self.md_path, "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except OSError as e:
            self._warn(f"{MD_NAME} 写入失败：{e}")

    def _rewrite_md(self, created=None):
        lines = self._md_header(created)
        for record in self.records:
            lines += self._record_lines(record)
        try:
            os.makedirs(self.run_dir, exist_ok=True)
            self._save_text(self.md_path, "\n".join(lines) + "\n")
        except OSError as e:
            self._warn(f"{MD_NAME} 写入失败：{e}")

    @staticmethod
    def _save_text(path, text):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)

    # ------------------------------------------------------------------
    # xlsx
    # ------------------------------------------------------------------
    def _write_xlsx(self):
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Alignment
            from openpyxl.utils import get_column_letter
        except ImportError:
            if not self._missing_warned:
                self._missing_warned = True
                self._warn("未安装 openpyxl，只写 markdown，不生成 xlsx。")
            return

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "题目与答案"
        sheet.append(list(HEADERS))
        for record in self.records:
            question = record.get("question") or ""
            if len(question) > MAX_CELL_CHARS:
                question = question[:MAX_CELL_CHARS] + "…（已截断）"
            # 简答题（S22）没有选项字母，「答案内容」直接写我方作答的文本
            content = record.get("answer") or answer_content(record)
            if len(content) > MAX_CELL_CHARS:
                content = content[:MAX_CELL_CHARS] + "…（已截断）"
            sheet.append([record["index"], record.get("time", ""),
                          record.get("qtype", ""), question,
                          content, record.get("correct") or ""])
        for index, width in enumerate(COL_WIDTHS, start=1):
            sheet.column_dimensions[get_column_letter(index)].width = width
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.freeze_panes = "A2"

        target = (os.path.join(self.run_dir, XLSX_BUSY_NAME)
                  if self._xlsx_blocked else self.xlsx_path)
        try:
            self._save_workbook(workbook, target)
            return
        except OSError as e:
            if self._xlsx_blocked:
                self._warn(f"{XLSX_NAME} 写入失败：{e}")
                return
            # 主文件被 Excel 打开时 Windows 会拒绝替换：改用固定备用名，
            # 后续题继续写它，避免每题都去撞一次主文件
            self._xlsx_blocked = True
            try:
                self._save_workbook(
                    workbook, os.path.join(self.run_dir, XLSX_BUSY_NAME))
                self._warn(f"{XLSX_NAME} 写入失败（{e}），"
                           f"已改写到 {XLSX_BUSY_NAME}")
            except OSError as e2:
                self._warn(f"{XLSX_NAME} 写入失败：{e2}")

    @staticmethod
    def _save_workbook(workbook, path):
        """先写临时文件再替换，避免作者崩在保存中途留下半截表。"""
        tmp = path + ".tmp"
        workbook.save(tmp)
        os.replace(tmp, path)
