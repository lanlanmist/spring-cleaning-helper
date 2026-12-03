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

# send_js / fill_js / press_js 的返回值：外壳据此判断“发出去了”还是“退回回车”
SENT_CLICK = "clicked"
SENT_ENTER = "enter"
NO_INPUT = "no-input"
NO_SEND = "no-send"
UNSUPPORTED_INPUT = "unsupported-input"
FILLED = "filled"          # fill_js 专用：字已经进输入框，但还没点发送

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


def _click_helper():
    """发送键的两个小工具：``__inner`` 找真正可点的节点，``__fire`` 派一整套指针事件。

    真机 2026-11-27（豆包）：`div[class*='send']` 命中的是**外层包装**
    `div.send-btn-wrapper`，真正带 `data-chat-action="send"` 的是它内部那个
    `<button id="flow-end-msg-send">`。click 只会向上冒泡，在包装上点内部
    按钮根本收不到——表现是“点了没反应”。所以一律先往内部找 button
    （找不到再往上找）。

    `__fire` 只是兜底：同一页面上公平比过（`_build/send_probe4`）——**合成**的
    pointerdown→click 五连对豆包无效（输入框里的 17 个字纹丝不动），只有原生
    `el.click()` 才真发得出去。所以调用方优先 `.click()`，只有 `.click`
    不是函数时才派这串事件——少数把提交挂在 pointerdown 上的站点靠它。
    """
    return (
        "function __inner(b){"
        "return b.querySelector('button')||b.closest('button')"
        "||b.querySelector('[role=button]')||b;}"
        "function __fire(t){"
        "var r=null;try{r=t.getBoundingClientRect();}catch(x){}"
        "var o={bubbles:true,cancelable:true,composed:true,view:window,"
        "button:0,buttons:1,clientX:r?r.left+r.width/2:0,"
        "clientY:r?r.top+r.height/2:0};"
        "['pointerdown','mousedown','pointerup','mouseup','click']"
        ".forEach(function(n){"
        "var C=(n.indexOf('pointer')===0&&window.PointerEvent)"
        "?window.PointerEvent:window.MouseEvent;"
        "try{t.dispatchEvent(new C(n,o));}catch(x){}});}"
    )


def probe_js(site):
    """探测一次页面状态：停止键在不在、发送键可不可用、最后一条回复多长、共有几条。

    返回 JSON 字符串：`{"stop":bool,"send":bool,"text":str,"count":int,"id":str}`。
    前三个字段是 `core/answer/wait.py:Probe` 的原有字段；`count` 是页面上
    助手消息的条数——连续两题的答案相同时（都答 "答案：A"），光看文本
    分不出“新回复”和“上一题还挂着”，只有多出来一条才是真凭据
    （2026-11-27 整组回归的真实事故）。

    `id` 是最后一条助手消息的编号：豆包在节点自身给 `data-message-id`；DeepSeek
    是虚拟列表，编号挂在祖先上（`data-virtual-list-item-key`）。页面都会把老
    节点摘掉，条数涨到头就不动了，那时相邻两题答案又相同时只有这个编号还能
    分出"又来了一条"（豆包 2026-12-01、DeepSeek 2026-12-03 两次真机）。所以
    先看自身的 `data-message-id`，没有就**往上最多 4 层**找这两种属性。站点
    两样都没有时是空串。
    """
    return (
        "(function(){%s"
        "var stop=__q(%s);"
        "var send=__q(%s);"
        "var nodes=[];"
        "try{nodes=document.querySelectorAll(%s);}catch(x){}"
        "var text='',id='';"
        "if(nodes.length){var last=nodes[nodes.length-1];"
        "text=(last.innerText||last.textContent||'');"
        "var up=last;"
        "for(var d=0;d<5&&up;d++){"
        "id=up.getAttribute('data-message-id')"
        "||up.getAttribute('data-virtual-list-item-key')||'';"
        "if(id)break;up=up.parentElement;}}"
        "var enabled=!!send&&!send.disabled"
        "&&send.getAttribute('aria-disabled')!=='true';"
        "return JSON.stringify({stop:!!stop,send:enabled,text:text,"
        "count:nodes.length,id:id});})()"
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


def _fill_body():
    """灌字片段：假定 `el`（输入框）与 `text` 已在作用域里。

    走原型链上的原生 value setter（React 只认这个），contenteditable 则用
    `execCommand('insertText')` 并自带 input 事件；遇到既不是输入框、也不可控的
    节点就回 `unsupported-input`。
    """
    return ("var tag=(el.tagName||'').toUpperCase();"
            "try{el.focus();}catch(x){}"
            "if(tag==='TEXTAREA'||tag==='INPUT'){"
            "var proto=el.constructor&&el.constructor.prototype;"
            "var d=proto?Object.getOwnPropertyDescriptor(proto,'value'):null;"
            "if(d&&d.set){d.set.call(el,text);}else{el.value=text;}"
            "el.dispatchEvent(new Event('input',{bubbles:true}));"
            "el.dispatchEvent(new Event('change',{bubbles:true}));}"
            "else if(el.isContentEditable){"
            "var r=document.createRange();r.selectNodeContents(el);"
            "var s=window.getSelection();s.removeAllRanges();s.addRange(r);"
            "if(!document.execCommand('insertText',false,text)){el.textContent=text;}}"
            "else{return '%s';}" % UNSUPPORTED_INPUT)


def send_js(site, text):
    """一次调用完成「灌字 + 点发送」，并带 Enter 兜底。

    ⚠ 真机上别用它发题：灌字与点击挤在同一帧里，React 还没重渲染——发送键
    要么还没挂上去（豆包在输入框为空时根本不渲染它），要么 onClick 闭包读到的
    仍是空文本，点了等于没点（`_build/send_probe5` 实测：回 `clicked` 但输入框
    里的 20 个字纹丝不动）。真发题走 `fill_js` → `press_js` 两次调用
    （`ui/browser.py:send_text`）；这里保留它给单脚本场景（探针、离线测试）用。

    返回上面那几个常量之一，外壳据此记日志。
    """
    return (
        ("(function(){%s%s"
         "var el=__q(%s);"
         "if(!el)return '%s';"
         "var text=%s;")
        % (_helper(), _click_helper(), _selectors(site, "input"), NO_INPUT,
           json.dumps(text, ensure_ascii=False))
        + _fill_body()
        + ("var btn=__q(%s);"
           "if(btn){var t=__inner(btn);"
           "if(t&&typeof t.click==='function'){t.click();}else{__fire(t);}"
           "return '%s';}"
           "var o={key:'Enter',code:'Enter',keyCode:13,which:13,"
           "bubbles:true,cancelable:true};"
           "['keydown','keypress','keyup'].forEach(function(t){"
           "el.dispatchEvent(new KeyboardEvent(t,o));});"
           "return '%s';})()" % (_selectors(site, "send"), SENT_CLICK, SENT_ENTER))
    )


def fill_js(site, text):
    """只把 text 灌进输入框，**不**点发送；返回 `filled` / `no-input` / `unsupported-input`。

    为何要拆成两步（豆包真机 2026-11-27）：站点把「发送键出现」与「点击生效」
    都挂在 React 重渲染上——输入框为空时页面上压根没有发送键；而灌字与点击
    挤在同一次 JS 调用里时，React 还没跑完那一轮渲染，点到的按钮或它的闭包
    还是旧的。拆开后中间那一拍往返就是给它重渲染的机会。
    """
    head = ("(function(){%s"
            "var el=__q(%s);"
            "if(!el)return '%s';"
            "var text=%s;") % (_helper(), _selectors(site, "input"), NO_INPUT,
                               json.dumps(text, ensure_ascii=False))
    return head + _fill_body() + "return '%s';})()" % FILLED


def press_js(site):
    """点发送键；`clicked` = 点到了，`no-send` = 页面上暂时没有发送键。

    必须在 `fill_js` 之后**单独**调用一次。目标一律先往内部找真正可点的
    `<button>`（见 `_click_helper`），优先原生 `click()`。
    """
    return (
        "(function(){%s%s"
        "var btn=__q(%s);"
        "if(!btn)return '%s';"
        "var t=__inner(btn);"
        "if(t&&typeof t.click==='function'){t.click();}else{__fire(t);}"
        "return '%s';})()"
        % (_helper(), _click_helper(), _selectors(site, "send"),
           NO_SEND, SENT_CLICK)
    )


def parse_probe(raw):
    """`probe_js` 的回值 → `{"stop":bool,"send":bool,"text":str,"count":int,"id":str}`。

    页面导航中 JS 可能返回 None 或半截字符串，这里一律当"读不到"，
    由 `wait.py` 按"仍在生成"处理，绝不把半截当最终答案。

    `count`（助手消息条数）缺省或给坏了都给 0：老站点/老脚本不返回这个
    字段，调用方按“条数没变”处理，退回到原来只看文本的判定。

    `id`（最后一条助手消息的 `data-message-id`）缺省或给坏了都给空串，
    同样退回只看文本/条数。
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
    msg_id = data.get("id")
    try:
        count = max(0, int(data.get("count") or 0))
    except (TypeError, ValueError):
        count = 0
    return {"stop": bool(data.get("stop")),
            "send": bool(data.get("send")),
            "text": text if isinstance(text, str) else "",
            "count": count,
            "id": msg_id if isinstance(msg_id, str) else ""}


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
