# -*- coding: utf-8 -*-
"""CDP 通道 `core/cdp.py`：端口按 pid、清理 forward、失败重连与 OCR 回退（S7.4）。

这里**不连真机**：`adb`、`/json/list`、WebSocket 三样都能从外面塞进来
（`run` / `http` / `ws_factory`），所以只需要一只记命令的假 adb、一个按表达式
分发的假 WebSocket。真机那一段由 `_build/cdp_live_check.py` 负责。

重点断言的几件事都是探针脚本做不到的：端口不是 9222 而是按 pid 算出来的、
`close()` 真的发了 `forward --remove`、`close()` 调两次只清理一次、
断连之后自动重连一次、CDP 不通时 `read_quiz()` 会回退到 OCR。
"""

import unittest

from adb_service import AdbError
from core import cdp as cdp_mod

UNIX_TEXT = """Num       RefCount Protocol Flags    Type St Inode Path
00000000: 00000002 00000000 00010000 0001 01 12345 @webview_devtools_remote_31634
00000000: 00000002 00000000 00010000 0001 01 12346 @webview_devtools_remote_41200
"""

QUIZ = {"ok": True, "type": "单选题", "index": "1/5", "stem": "题干",
        "options": [{"label": "A", "text": "选项甲", "px": [10, 20]}],
        "route": "#/home/dailyExercises", "js_ms": 1.2}

NOT_QUIZ = {"ok": False, "reason": "未找到 .card 节点"}


class Logs(object):
    def __init__(self):
        self.lines = []

    def append(self, text):
        self.lines.append(text)

    def text(self):
        return "\n".join(self.lines)


class Hooks(object):
    def __init__(self, logs):
        self.logs = logs

    def on_log(self, message):
        self.logs.append(message)


class FakeAdb(object):
    """只认 /proc/net/unix、/proc/<pid>/cmdline 与 forward 的假 adb；其余命令一律当测试写错。"""

    def __init__(self, unix_text=UNIX_TEXT, fail_forward=False,
                 fail_remove=False, procs=None):
        self.unix_text = unix_text
        self.fail_forward = fail_forward
        self.fail_remove = fail_remove
        self.procs = dict(procs or {})
        self.calls = []

    def _device_args(self):
        return ["-s", "S1"]

    def _run(self, args):
        self.calls.append(list(args))
        joined = " ".join(args)
        if "cat /proc/net/unix" in joined:
            return self.unix_text
        if "cmdline" in joined:
            pid = joined.split("/proc/")[1].split("/")[0]
            if pid not in self.procs:
                raise AdbError("cat: /proc/%s/cmdline: Permission denied" % pid)
            return self.procs[pid] + "\x00"
        if "--remove" in joined:
            if self.fail_remove:
                raise AdbError("no such forward")
            return ""
        if "forward" in joined:
            if self.fail_forward:
                raise AdbError("cannot bind tcp")
            return ""
        raise AssertionError("意外的 adb 命令：%s" % joined)

    def forwards(self):
        return [c for c in self.calls if "forward" in " ".join(c)]


class FakeWS(object):
    """按表达式内容分发的假 WebSocket；`errors` 与工厂共享，按序抛出。"""

    def __init__(self, url, payloads=None, errors=None):
        self.url = url
        self.payloads = payloads if payloads is not None else {}
        self.errors = errors if errors is not None else []
        self.closed = False
        self.calls = []

    def eval_json(self, expr, cmd_api=False):
        self.calls.append(expr)
        if self.errors:
            raise self.errors.pop(0)
        if "card.querySelector" in expr:
            return self.payloads.get("quiz")
        return self.payloads.get("nodes")

    def evaluate(self, expr, cmd_api=False):
        self.calls.append(expr)
        if self.errors:
            raise self.errors.pop(0)
        return "ok"

    def close(self):
        self.closed = True


def pages_for(port):
    """两份 page 目标：一份在答题页（可见），一份是结果页（不可见）。"""
    return [
        {"type": "page", "description": '{"visible":true}',
         "url": "http://localhost/microApp/1/szjnXxqh/index.html#/home/dailyAnswerRes",
         "webSocketDebuggerUrl": "ws://127.0.0.1:%d/devtools/page/RES" % port},
        {"type": "page", "description": '{"visible":true}',
         "url": "http://localhost/microApp/1/szjnXxqh/index.html#/home/dailyExercises",
         "webSocketDebuggerUrl": "ws://127.0.0.1:%d/devtools/page/QUIZ" % port},
    ]


def build(want=None, payloads=None, ws_errors=None, port=None, package=None,
          **adb_kwargs):
    """装一只假 adb + 假 http + 假 ws，返回 `(cdp, adb, 建过的 ws, logs)`。"""
    logs = Logs()
    adb = FakeAdb(**adb_kwargs)
    made = []
    errors = list(ws_errors or [])

    def http(url):
        adb.calls.append(["HTTP", url])
        port_text = url.split(":")[2].split("/")[0]
        return pages_for(int(port_text))

    def ws_factory(url):
        ws = FakeWS(url, payloads=payloads, errors=errors)
        made.append(ws)
        return ws

    cdp = cdp_mod.Cdp(adb=adb, hooks=Hooks(logs), want=want, port=port,
                      package=package, http=http, ws_factory=ws_factory,
                      clock=lambda: 0.0)
    return cdp, adb, made, logs


def remove_calls(adb):
    return [c for c in adb.calls if "--remove" in " ".join(c)]


class PortForPidTest(unittest.TestCase):
    def test_port_is_derived_from_pid(self):
        self.assertEqual(31634 % 200, 34)
        self.assertEqual(cdp_mod.port_for_pid(31634), 9300 + 34)

    def test_port_stays_inside_span(self):
        for pid in (1, 31634, 41200, 999999):
            port = cdp_mod.port_for_pid(pid)
            self.assertGreaterEqual(port, cdp_mod.DEFAULT_PORT)
            self.assertLess(port, cdp_mod.DEFAULT_PORT + cdp_mod.PORT_SPAN)

    def test_port_never_looks_like_chrome_9222(self):
        self.assertNotEqual(cdp_mod.port_for_pid(9222), 9222)
        self.assertGreaterEqual(cdp_mod.port_for_pid(9222), 9300)

    def test_bad_pid_falls_back_to_base(self):
        self.assertEqual(cdp_mod.port_for_pid(None), cdp_mod.DEFAULT_PORT)
        self.assertEqual(cdp_mod.port_for_pid("abc"), cdp_mod.DEFAULT_PORT)


class ParseSocketsTest(unittest.TestCase):
    def test_all_candidates_in_order(self):
        found = cdp_mod.parse_sockets(UNIX_TEXT)
        self.assertEqual([pid for _name, pid in found], ["31634", "41200"])

    def test_latest_is_the_last_one(self):
        # /proc 里带前导 `@`，取回来的名字要去掉（adb 要裸名）
        self.assertEqual(cdp_mod.latest_socket(UNIX_TEXT),
                         ("webview_devtools_remote_41200", "41200"))

    def test_no_webview_returns_none(self):
        self.assertIsNone(cdp_mod.latest_socket("0000: 0001 01 1 @/dev/socket/adbd\n"))
        self.assertIsNone(cdp_mod.latest_socket(""))


class PickPageTest(unittest.TestCase):
    def test_want_matches_url_substring(self):
        page = cdp_mod.pick_page(pages_for(9310), "dailyAnswerRes")
        self.assertTrue(page["url"].endswith("#/home/dailyAnswerRes"))

    def test_unmatched_want_raises_with_existing_urls(self):
        with self.assertRaises(cdp_mod.CdpError) as ctx:
            cdp_mod.pick_page(pages_for(9310), "nope")
        self.assertIn("dailyExercises", str(ctx.exception))

    def test_skips_non_page_targets(self):
        pages = [{"type": "iframe", "url": "x"},
                 {"type": "page", "url": "y", "webSocketDebuggerUrl": "ws://y"}]
        self.assertEqual(cdp_mod.pick_page(pages)["url"], "y")

    def test_no_page_target_raises(self):
        with self.assertRaises(cdp_mod.CdpError):
            cdp_mod.pick_page([])


class OpenTest(unittest.TestCase):
    def test_forward_uses_pid_port_not_9222(self):
        cdp, adb, _made, _logs = build()
        cdp.open()
        forwards = adb.forwards()
        self.assertEqual(forwards,
                         [["-s", "S1", "forward", "tcp:9300",
                           "localabstract:webview_devtools_remote_41200"]])
        self.assertNotIn("9222", " ".join(" ".join(c) for c in adb.calls))

    def test_http_list_queried_on_derived_port(self):
        cdp, adb, _made, _logs = build()
        cdp.open()
        urls = [c[1] for c in adb.calls if c[0] == "HTTP"]
        self.assertEqual(urls, ["http://127.0.0.1:9300/json/list"])

    def test_want_picks_the_right_page(self):
        cdp, _adb, made, _logs = build(want="dailyAnswerRes")
        cdp.open()
        self.assertTrue(made[0].url.endswith("/devtools/page/RES"))

    def test_visible_page_preferred_without_want(self):
        cdp, _adb, made, _logs = build()
        cdp.open()
        self.assertTrue(made[0].url.endswith("/devtools/page/RES"))

    def test_log_reports_socket_pid_and_port(self):
        cdp, _adb, _made, logs = build()
        cdp.open()
        self.assertIn("pid 41200", logs.text())
        self.assertIn("tcp:9300", logs.text())

    def test_open_is_repeatable(self):
        cdp, adb, made, _logs = build()
        cdp.open()
        cdp.open()
        self.assertTrue(made[0].closed)
        self.assertEqual(len([c for c in adb.forwards() if "--remove" in c]), 1)


class CloseTest(unittest.TestCase):
    def test_close_removes_forward_and_socket(self):
        cdp, adb, made, _logs = build()
        cdp.open()
        cdp.close()
        self.assertTrue(made[0].closed)
        self.assertEqual(remove_calls(adb), [["-s", "S1", "forward", "--remove",
                                              "tcp:9300"]])
        self.assertIsNone(cdp.port)

    def test_second_close_sends_nothing(self):
        cdp, adb, _made, _logs = build()
        cdp.open()
        cdp.close()
        before = len(adb.calls)
        cdp.close()
        self.assertEqual(len(adb.calls), before)

    def test_remove_failure_only_logs(self):
        cdp, _adb, _made, logs = build(fail_remove=True)
        cdp.open()
        cdp.close()
        self.assertIn("撤销 tcp:9300", logs.text())

    def test_context_manager_closes(self):
        cdp, adb, made, _logs = build()
        with cdp:
            cdp.open()
        self.assertTrue(made[0].closed)
        self.assertEqual(len(remove_calls(adb)), 1)


class ProcessNameTest(unittest.TestCase):
    """`/proc/<pid>/cmdline` 的输出 → 进程名。"""

    def test_nul_padded_package(self):
        self.assertEqual(cdp_mod.process_name("com.jnbank.jnsg\x00\x00"), "com.jnbank.jnsg")

    def test_argv_with_arguments(self):
        self.assertEqual(cdp_mod.process_name("com.foo --flag=1\x00"), "com.foo")

    def test_empty_reads_as_empty(self):
        self.assertEqual(cdp_mod.process_name(""), "")
        self.assertEqual(cdp_mod.process_name(None), "")


class PackageSocketTest(unittest.TestCase):
    """手机上不止一个 WebView 调试口时，按包名认领 pid（S17，2026-12-03 真机）。"""

    # 真机那一屏：目标 App 在前，NGA 客户端在后（旧逻辑取最后一个就选错了）
    PROCS = {"31634": "com.jnbank.jnsg", "41200": "gov.pianzong.androidnga"}

    def test_picks_the_target_app_not_the_last_socket(self):
        cdp, adb, _made, _logs = build(package="com.jnbank.jnsg", procs=self.PROCS)
        cdp.open()
        self.assertEqual(cdp.pid, "31634")
        targets = [c for c in adb.forwards() if "--remove" not in c]
        self.assertIn("localabstract:webview_devtools_remote_31634", targets[0])

    def test_newest_socket_wins_within_the_same_app(self):
        text = (UNIX_TEXT
                + "00000000: 00000002 00000000 00010000 0001 01 12347 "
                  "@webview_devtools_remote_50001\n")
        cdp, _adb, _made, _logs = build(
            package="com.jnbank.jnsg", unix_text=text,
            procs={"31634": "com.jnbank.jnsg", "41200": "gov.pianzong.androidnga",
                   "50001": "com.jnbank.jnsg"})
        cdp.open()
        self.assertEqual(cdp.pid, "50001")

    def test_falls_back_to_last_when_no_cmdline_is_readable(self):
        """老系统读不到 /proc/*/cmdline：宁可退回旧行为，也不让整条 CDP 断掉。"""
        cdp, _adb, _made, _logs = build(package="com.jnbank.jnsg")
        cdp.open()
        self.assertEqual(cdp.pid, "41200")

    def test_other_app_only_is_a_channel_error(self):
        cdp, _adb, made, _logs = build(
            package="com.jnbank.jnsg", procs={"41200": "gov.pianzong.androidnga"})
        with self.assertRaises(cdp_mod.CdpError) as ctx:
            cdp.open()
        self.assertIn("com.jnbank.jnsg", str(ctx.exception))
        self.assertIn("gov.pianzong.androidnga", str(ctx.exception))
        self.assertEqual([], made)

    def test_no_package_keeps_the_old_behaviour(self):
        cdp, _adb, _made, _logs = build()
        cdp.open()
        self.assertEqual(cdp.pid, "41200")


class FailureTest(unittest.TestCase):
    def test_no_webview_socket_raises(self):
        cdp, _adb, made, _logs = build(unix_text="nothing here\n")
        with self.assertRaises(cdp_mod.CdpError) as ctx:
            cdp.open()
        self.assertIn("WebView 调试", str(ctx.exception))
        self.assertEqual(made, [])

    def test_forward_failure_raises_without_ws(self):
        cdp, adb, made, _logs = build(fail_forward=True)
        with self.assertRaises(cdp_mod.CdpError):
            cdp.open()
        self.assertEqual(made, [])
        self.assertEqual(remove_calls(adb), [])

    def test_quiz_without_open_opens_lazily(self):
        cdp, _adb, made, _logs = build(payloads={"quiz": QUIZ})
        self.assertEqual(cdp.quiz(), QUIZ)
        self.assertEqual(len(made), 1)


class ReadTest(unittest.TestCase):
    def test_quiz_returns_payload_and_logs_ms(self):
        cdp, _adb, _made, logs = build(payloads={"quiz": QUIZ})
        self.assertEqual(cdp.quiz()["index"], "1/5")
        self.assertIn("CDP 读答题页", logs.text())

    def test_nodes_returns_payload(self):
        cdp, _adb, _made, _logs = build(payloads={"nodes": {"nodes": [1, 2]}})
        self.assertEqual(cdp.nodes(), {"nodes": [1, 2]})

    def test_reconnect_once_after_drop(self):
        cdp, adb, made, logs = build(payloads={"quiz": QUIZ},
                                     ws_errors=[cdp_mod.CdpError("对端关闭了 CDP 连接")])
        self.assertEqual(cdp.quiz(), QUIZ)
        self.assertEqual(len(made), 2)
        self.assertIn("重连一次", logs.text())
        self.assertEqual(len([c for c in adb.forwards() if "--remove" in c]), 1)

    def test_two_failures_raise(self):
        err = cdp_mod.CdpError("对端关闭了 CDP 连接")
        cdp, _adb, made, _logs = build(payloads={"quiz": QUIZ},
                                       ws_errors=[err, cdp_mod.CdpError("还是没连上")])
        with self.assertRaises(cdp_mod.CdpError) as ctx:
            cdp.quiz()
        self.assertIn("还是没连上", str(ctx.exception))
        self.assertEqual(len(made), 2)

    def test_evaluate_returns_raw_value(self):
        cdp, _adb, _made, _logs = build()
        self.assertEqual(cdp.evaluate("1+1"), "ok")

    def test_evaluate_does_not_log_every_read(self):
        """S22：简答题 0.4s 轮询一次，每次都记一行会把日志刷满。"""
        cdp, _adb, _made, logs = build()
        for _ in range(5):
            self.assertEqual(cdp.evaluate("1+1"), "ok")
        self.assertNotIn("CDP 读表达式", logs.text())

    def test_evaluate_failure_still_logs(self):
        """静默的是“成功那行”，断连重连照旧要说一声。"""
        cdp, _adb, _made, logs = build(
            ws_errors=[cdp_mod.CdpError("对端关闭了 CDP 连接")])
        self.assertEqual(cdp.evaluate("1+1"), "ok")
        self.assertIn("重连一次", logs.text())


class NormalizeQuizTest(unittest.TestCase):
    """DOM 里的两处脏数据：题干带 `[题目：]`、选项文字带重复字母。"""

    # 真机 2026-11 读到的原样（重点业务的判断题第一题）
    RAW = {
        "ok": True, "type": "判断题", "index": "1/5",
        "route": "#/home/dailyExercises",
        "stem": "[题目：]借款人贷款当前出现欠息、当前出现逾期的可以使用周转易",
        "options": [
            {"label": "A", "text": "A:正确", "raw": "A.A:正确", "px": [540, 755]},
            {"label": "B", "text": "B:错误", "raw": "B.B:错误", "px": [540, 918]},
        ],
    }

    def test_stem_marker_removed(self):
        clean = cdp_mod.normalize_quiz(self.RAW)
        self.assertTrue(clean["stem"].startswith("借款人贷款"))
        self.assertNotIn("题目", clean["stem"])

    def test_option_label_stripped_once_more(self):
        clean = cdp_mod.normalize_quiz(self.RAW)
        self.assertEqual([o["text"] for o in clean["options"]], ["正确", "错误"])

    def test_raw_and_px_kept(self):
        clean = cdp_mod.normalize_quiz(self.RAW)
        self.assertEqual([o["raw"] for o in clean["options"]],
                         ["A.A:正确", "B.B:错误"])
        self.assertEqual([o["px"] for o in clean["options"]],
                         [[540, 755], [540, 918]])
        self.assertEqual(clean["route"], "#/home/dailyExercises")

    def test_original_not_mutated(self):
        cdp_mod.normalize_quiz(self.RAW)
        self.assertEqual(self.RAW["options"][0]["text"], "A:正确")

    def test_not_a_quiz_page_untouched(self):
        self.assertIs(cdp_mod.normalize_quiz(NOT_QUIZ), NOT_QUIZ)
        self.assertIsNone(cdp_mod.normalize_quiz(None))

    def test_english_word_is_not_an_option_label(self):
        self.assertEqual(cdp_mod.clean_option("f(x) 的定义域"), "f(x) 的定义域")
        self.assertEqual(cdp_mod.clean_option("每两年"), "每两年")

    def test_bare_label_is_not_erased(self):
        self.assertEqual(cdp_mod.clean_option("A."), "A.")

    def test_quiz_via_cdp_is_normalized(self):
        cdp, _adb, _made, _logs = build(payloads={"quiz": self.RAW})
        data = cdp.quiz()
        self.assertEqual(data["stem"][:4], "借款人贷")
        self.assertEqual(data["options"][1]["text"], "错误")


class DirtyCodeStem20261204Test(unittest.TestCase):
    """S20：带代码块的题干，`textContent` 会把 UI 文案与副本一起读进来。

    下面这段 366 字是 2026-12-04 真机原样（`_build/s20_live/dom_quiz.json`）：
    题目下方那段 Java 代码在 DOM 里存了两份（`pre` 的高亮版 + 隐藏 `textarea`
    的原文），拼起来是「复制 + 第一份 + java标签 + 第二份」，首尾粘成
    `}javapublic class Test {`——根本不是合法代码，模型只能判成“编译错误”。

    `JS_QUIZ` 已按 DOM 结构拼干净（`s20_live/_dom.py` 的探针验过），这里测的是
    **兜底**：`clean_stem()` 拿到这种脏文本也能还原成一份干净题干。
    """

    RAW = (
        "在Java中，以下代码执行时会输出什么？\n"
        "复制public class Test {\n"
        "    public static void main(String[] args) {\n"
        "        ((Test)null).display();\n"
        "    }\n"
        "    public static void display() { System.out.println(\"SHOW\"); }\n"
        "}\n"
        "javapublic class Test {\n"
        "    public static void main(String[] args) {\n"
        "        ((Test)null).display();\n"
        "    }\n"
        "    public static void display() { System.out.println(\"SHOW\"); }\n"
        "}"
    )

    CLEAN = (
        "在Java中，以下代码执行时会输出什么？\n"
        "public class Test {\n"
        "    public static void main(String[] args) {\n"
        "        ((Test)null).display();\n"
        "    }\n"
        "    public static void display() { System.out.println(\"SHOW\"); }\n"
        "}"
    )

    def test_fixture_is_the_real_dirty_stem(self):
        self.assertEqual(len(self.RAW), 366)
        self.assertIn("javapublic", self.RAW)

    def test_button_word_and_duplicate_copy_are_dropped(self):
        self.assertEqual(cdp_mod.clean_stem(self.RAW), self.CLEAN)

    def test_only_one_copy_of_the_code_survives(self):
        clean = cdp_mod.clean_stem(self.RAW)
        self.assertEqual(clean.count("public class Test"), 1)
        self.assertNotIn("复制", clean)
        self.assertNotIn("javapublic", clean.replace(" ", ""))
        self.assertTrue(clean.endswith("}"))

    def test_cleaning_is_idempotent(self):
        self.assertEqual(cdp_mod.clean_stem(cdp_mod.clean_stem(self.RAW)),
                         self.CLEAN)

    def test_standalone_button_line_is_dropped(self):
        stem = "以下代码的输出是？\n复制\nSystem.out.println(1);"
        self.assertEqual(cdp_mod.clean_stem(stem),
                         "以下代码的输出是？\nSystem.out.println(1);")

    def test_two_different_blocks_are_both_kept(self):
        """两段不一样的代码是题面（对比类题目），不许当重复折叠掉。"""
        stem = ("比较下面两段代码：\n"
                "int a = 1;\nreturn a;\n"
                "int b = 2;\nreturn b;")
        self.assertEqual(cdp_mod.clean_stem(stem), stem)

    def test_plain_english_words_are_not_mistaken_for_a_language_tag(self):
        stem = "public class 与 interface class 有什么区别？"
        self.assertEqual(cdp_mod.clean_stem(stem), stem)

    def test_short_duplicate_is_left_alone(self):
        """只重复两行时不动：那更可能是题面本身。"""
        stem = "第一段：\nrun();\n第二段：\nrun();"
        self.assertEqual(cdp_mod.clean_stem(stem), stem)

    def test_normalize_quiz_cleans_the_code_stem(self):
        data = dict(QUIZ, stem=self.RAW)
        self.assertEqual(cdp_mod.normalize_quiz(data)["stem"], self.CLEAN)


class FakeSpine(object):
    """只提供 `read_quiz()` 用到的两样东西。"""

    def __init__(self, lines, hooks=None):
        self.lines = lines
        self.hooks = hooks
        self.calls = 0

    def wait_page(self):
        self.calls += 1
        return None, self.lines


class FakeQuizCdp(object):
    def __init__(self, data=None, error=None, hooks=None):
        self.data = data
        self.error = error
        self.hooks = hooks
        self.calls = 0

    def quiz(self):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.data


class ReadQuizTest(unittest.TestCase):
    def test_cdp_hit(self):
        cdp = FakeQuizCdp(data=QUIZ)
        spine = FakeSpine([("box", "text")])
        self.assertEqual(cdp_mod.read_quiz(cdp, spine), ("cdp", QUIZ))
        self.assertEqual(spine.calls, 0)

    def test_not_a_quiz_page_is_not_a_failure(self):
        cdp = FakeQuizCdp(data=NOT_QUIZ)
        spine = FakeSpine([])
        self.assertEqual(cdp_mod.read_quiz(cdp, spine), ("cdp", NOT_QUIZ))
        self.assertEqual(spine.calls, 0)

    def test_falls_back_to_ocr_when_cdp_down(self):
        logs = Logs()
        cdp = FakeQuizCdp(error=cdp_mod.CdpError("没发现 webview_devtools_remote"),
                          hooks=Hooks(logs))
        lines = [("box", "单选题 1/5")]
        spine = FakeSpine(lines)
        self.assertEqual(cdp_mod.read_quiz(cdp, spine), ("ocr", lines))
        self.assertEqual(spine.calls, 1)
        self.assertIn("回退 OCR", logs.text())

    def test_empty_cdp_answer_falls_back(self):
        spine = FakeSpine([("box", "题干")])
        self.assertEqual(cdp_mod.read_quiz(FakeQuizCdp(data=None), spine)[0], "ocr")

    def test_no_channel_at_all(self):
        self.assertEqual(cdp_mod.read_quiz(None, None), ("none", None))


if __name__ == "__main__":
    unittest.main()
