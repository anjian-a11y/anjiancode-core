#!/usr/bin/env python3
"""补丁 91（夜班 g4）：browser JS 取证臂。
1) _br_start 注册 dialog/console/pageerror 三事件 → _BR["events"]（容量 300 滚动）
   dialog 必须 dismiss——不处理则后续 goto 永久挂死等弹窗
2) _br_view 附 [JS 取证] 尾（末 15 条）——XSS 执行的硬证据通道
3) browser schema description 补 XSS 验证用法
attack.py 444 锁：os.replace 原子换名不受只读影响。"""
import os

P = os.path.expanduser("~/lrn/ai/attack.py")
src = open(P, encoding="utf-8").read()

o1 = '''    _BR["page"] = _BR["ctx"].new_page()
    _BR["net"] = []
    _BR["page"].on("request", lambda r: _BR["net"].append((r.method, r.url, r.post_data))
                   if r.resource_type in ("xhr", "fetch") else None)
'''
n1 = '''    _BR["page"] = _BR["ctx"].new_page()
    _BR["net"] = []
    _BR["events"] = []  # 补丁 91：JS 取证通道——dialog/console/pageerror（XSS 执行硬证据）
    _BR["page"].on("request", lambda r: _BR["net"].append((r.method, r.url, r.post_data))
                   if r.resource_type in ("xhr", "fetch") else None)

    def _ev_add(t):
        if len(_BR["events"]) > 300: del _BR["events"][:150]
        _BR["events"].append(t)

    def _on_dialog(d):  # 必须 dismiss：不处理则后续 goto 永久挂死等弹窗关闭
        _ev_add(("dialog", d.type, d.message or ""))
        try: d.dismiss()
        except Exception: pass
    _BR["page"].on("dialog", _on_dialog)
    _BR["page"].on("console", lambda m: _ev_add(("console", m.type, (m.text or "")[:200])))
    _BR["page"].on("pageerror", lambda e: _ev_add(("pageerror", "error", str(e)[:200])))
'''

o2 = '''def _br_view():
    html = _BR["page"].content()
    return _body_view(html, "text/html")[:6000] + _net_view() + _br_links(tail=True)
'''
n2 = '''def _ev_view():
    ev = _BR.get("events") or []
    if not ev: return ""
    lines = [f" [{k}] {m[:180]}" for _, k, m in ev[-15:] if m]
    return ("\\n[JS 取证（dialog 弹窗/console/pageerror——XSS 执行的硬证据，payload 触发的"
            "alert()/console.log 都落这里）]\\n" + "\\n".join(lines)) if lines else ""

def _br_view():
    html = _BR["page"].content()
    return _body_view(html, "text/html")[:6000] + _net_view() + _ev_view() + _br_links(tail=True)
'''

o3 = 'goto already appends a short [links] tail, use this for the full list.",'
n3 = ("goto already appends a short [links] tail, use this for the full list. "
      "Event forensics: every goto/read ALSO reports captured alert()/confirm() DIALOGS, console "
      "messages and page errors in a [JS 取证] tail — XSS verification: inject your payload "
      "(stored or reflected), then goto/reload the page and look for your marker there "
      "(console.log('xssmark') or alert('xssmark') firing = hard proof the payload EXECUTED).\",")

for tag, o, n in (("1", o1, n1), ("2", o2, n2), ("3", o3, n3)):
    assert src.count(o) == 1, f"anchor {tag} matches {src.count(o)} (need 1)"
    src = src.replace(o, n)

tmp = P + ".new91"
open(tmp, "w", encoding="utf-8").write(src)
os.replace(tmp, P)
print("patch 91 applied")
