# -*- coding: utf-8 -*-
"""网页侧的 JS 片段（S6b）：把 `sites.py` 的选择器翻成能直接跑的一段脚本。

这一层是纯字符串拼装，不 import Qt，所以能像 `extract.py` 一样离线回归。

两条约定，都是探针逼出来的：

1. **一律回传 JSON 字符串**。QML 的 `runJavaScript` 把结果转成 QVariant，
   直接把对象回传会变成 QVariantMap，嵌套数组/中文在 PySide 侧的转换并不可靠；
   用 `JSON.stringify` 转一层字符串，Python 侧 `json.loads` 一次就稳。
2. **整段脚本是一个 IIFE 表达式**，不做语句拼接。`runJavaScript` 对语句序列
   的返回值没有定义，表达式才能保证拿到结果。

选择器表来自 `core/answer/sites.py`，字段名与 params.json 里的适配器一致：
`input` / `send` / `assistant` / `stop`。
"""

import json

# send_js 的返回值：外壳据此判断"点了发送"还是"退回回车"
SENT_CLICK = "clicked"
SENT_ENTER = "enter"
NO_INPUT = "no-input"
NO_SEND = "no-send"
UNSUPPORTED_INPUT = "unsupported-input"

# 网页上那些「复制 / 点赞 / 重新生成」按钮的文字，读回复时要剥掉
TOOLBAR_WORDS = ("复制", "拷贝", "点赞", "点踩", "收藏", "分享", "重新生成",
                 "regenerate", "copy", "like", "dislike", "share")


def _selectors(site, key):
    """取一个选择器字段，统一成 JSON 数组字面量（空值就是 `[]`）。"""
    value = site.get(key) if isinstance(site, dict) else None
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        value = []
    # 只留非空字符串：`sites.normalize_sites` 已经过滤过一遍，这里再兜一层——
    # 手改 params.json 写出 `null` / 数字时不该变成 `querySelector('None')`
    value = [v for v in value if isinstance(v, str) and v.strip()]
    # ensure_ascii=False：选择器里可能有中文（`button[aria-label*='停止']`），
    # 转义成 \uXXXX 也能跑，但真机上出问题时要对着日志读，保留原文更好读
    return json.dumps(value, ensure_ascii=False)


def _helper():
    """`__q(sels)`：按顺序试选择器，返回第一个命中的元素。"""
    return ("function __q(s){for(var i=0;i<s.length;i++){try{"
            "var e=document.querySelector(s[i]);if(e)return e;}catch(x){}}"
            "return null;}")


def probe_js(site):
    """探测一次页面状态：停止键在不在、发送键可不可用、最后一条回复多长。

    返回 JSON 字符串：`{"stop":bool,"send":bool,"text":str}`。
    ——正好是 `core/answer/wait.py:Probe` 要的三个字段。
    """
    return (
        "(function(){%s"
        "var stop=__q(%s);"
        "var send=__q(%s);"
        "var nodes=[];"
        "try{nodes=document.querySelectorAll(%s);}catch(x){}"
        "var text='';"
        "if(nodes.length){var last=nodes[nodes.length-1];"
        "text=(last.innerText||last.textContent||'');}"
        "var enabled=!!send&&!send.disabled"
        "&&send.getAttribute('aria-disabled')!=='true';"
        "return JSON.stringify({stop:!!stop,send:enabled,text:text});})()"
        % (_helper(), _selectors(site, "stop"), _selectors(site, "send"),
           json.dumps(site.get("assistant") if isinstance(site, dict) else None,
                      ensure_ascii=False)
           if isinstance(site, dict) and site.get("assistant") else "''")
    )


def read_js(site):
    """只读最后一条助手消息的正文（发送前确认输入框已清空之类的场合用）。"""
    return (
        "(function(){%s"
        "var nodes=[];"
        "try{nodes=document.querySelectorAll(%s);}catch(x){}"
        "if(!nodes.length)return '';"
        "var last=nodes[nodes.length-1];"
        "return (last.innerText||last.textContent||'');})()"
        % (_helper(),
           json.dumps(site.get("assistant") if isinstance(site, dict) else None,
                      ensure_ascii=False)
           if isinstance(site, dict) and site.get("assistant") else "''")
    )


def input_text_js(site):
    """只读输入框当前内容（`send_text` 事后校验「字有没有被收走」）。

    读不到输入框返回 JSON 的 null（Python 侧是 None），已清空返回空串——
    两者含义不同，调用方不能混为一谈。
    """
    return (
        "(function(){%s"
        "var el=__q(%s);"
        "if(!el)return null;"
        "var tag=(el.tagName||'').toUpperCase();"
        "if(tag==='TEXTAREA'||tag==='INPUT')return el.value||'';"
        "if(el.isContentEditable)return el.innerText||el.textContent||'';"
        "return null;})()"
        % (_helper(), _selectors(site, "input"))
    )


def send_js(site, text):
    """把 text 灌进输入框并发送，全程纯 JS，不碰剪贴板也不碰鼠标。

    - `textarea` / `input`：走原型链上的原生 value setter，再派发 input 事件
      （React 这类框架只在原生 setter 上生效，直接 `el.value=` 它不认）；
    - `contenteditable`：选中该节点后 `execCommand('insertText')`，自带 input 事件；
    - 找到发送键就点它，找不到再合成 Enter 的三个键盘事件。
    返回上面那几个常量之一，外壳据此记日志。
    """
    return (
        "(function(){%s"
        "var el=__q(%s);"
        "if(!el)return '%s';"
        "var text=%s;"
        "var tag=(el.tagName||'').toUpperCase();"
        "try{el.focus();}catch(x){}"
        "if(tag==='TEXTAREA'||tag==='INPUT'){"
        "var proto=el.constructor&&el.constructor.prototype;"
        "var d=proto?Object.getOwnPropertyDescriptor(proto,'value'):null;"
        "if(d&&d.set){d.set.call(el,text);}else{el.value=text;}"
        "el.dispatchEvent(new Event('input',{bubbles:true}));"
        "el.dispatchEvent(new Event('change',{bubbles:true}));"
        "}else if(el.isContentEditable){"
        "var r=document.createRange();r.selectNodeContents(el);"
        "var s=window.getSelection();s.removeAllRanges();s.addRange(r);"
        "if(!document.execCommand('insertText',false,text)){el.textContent=text;}"
        "}else{return '%s';}"
        "var btn=__q(%s);"
        "if(btn){btn.click();return '%s';}"
        "var o={key:'Enter',code:'Enter',keyCode:13,which:13,"
        "bubbles:true,cancelable:true};"
        "['keydown','keypress','keyup'].forEach(function(t){"
        "el.dispatchEvent(new KeyboardEvent(t,o));});"
        "return '%s';})()"
        % (_helper(), _selectors(site, "input"), NO_INPUT,
           json.dumps(text, ensure_ascii=False), UNSUPPORTED_INPUT,
           _selectors(site, "send"), SENT_CLICK, SENT_ENTER)
    )


def parse_probe(raw):
    """`probe_js` 的回值 → `{"stop":bool,"send":bool,"text":str}`；坏值 None。

    页面导航中 JS 可能返回 None 或半截字符串，这里一律当"读不到"，
    由 `wait.py` 按"仍在生成"处理，绝不把半截当最终答案。
    """
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    text = data.get("text")
    return {"stop": bool(data.get("stop")),
            "send": bool(data.get("send")),
            "text": text if isinstance(text, str) else ""}


def clean_reply(text):
    """剥掉工具栏文字（复制/点赞/重新生成…）与首尾空白。

    只按整行匹配：回复正文里出现"复制"两个字（"浅复制与深复制的区别"）
    是正常内容，不能整段删掉。
    """
    if not isinstance(text, str) or not text.strip():
        return ""
    kept = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = line.strip()
        if not stripped:
            kept.append("")
            continue
        low = stripped.lower()
        if len(stripped) <= 6 and any(w in low or w in stripped
                                      for w in TOOLBAR_WORDS):
            continue
        kept.append(line.rstrip())
    return "\n".join(kept).strip()


def send_ok(result):
    """`send_js` 的回值是否表示"确实发出去了"。"""
    return result in (SENT_CLICK, SENT_ENTER)


# 回值 → 日志里那句中文。真机上光看 `no-send` 不知道要干什么，
# 写清楚"找不到输入框"和"点了没发出去"是两件事。
RESULT_NAMES = {
    SENT_CLICK: "点击发送键",
    SENT_ENTER: "回车发送",
    NO_INPUT: "页面上找不到输入框",
    NO_SEND: "点了发送键但没发出去",
    UNSUPPORTED_INPUT: "输入框类型不认识",
}


def describe(result):
    """`send_js` 的回值 → 一句中文说明（日志与提示用）。"""
    return RESULT_NAMES.get(result) or ("未知原因：%s" % (result or "无回值"))
