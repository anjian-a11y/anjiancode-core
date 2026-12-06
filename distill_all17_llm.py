#!/usr/bin/env python3
import os
"""all17 战场数据 → BigBang(18085) 蒸馏 → 打法卡（auto卡格式，供回灌 skill_index）。
只读战场 + 只打本地 llama-server，不碰 api 模型。
产出后处理（蒸馏产线固化，替代人肉）：剥围栏/lstrip/type 白名单归一——检索端
_keys_from_index 用 ^\\x00?\\[auto卡 行首锚，模型带缩进即失配；type 归一防 "recon@"
"IDOR 读取" 这类措辞漂移导致 key 口径分叉。"""
import json, os, re

RUN = os.path.expanduser("~/lrn/ai/run")
TG = "all17_example_com_#_ai-tab7"
summary = open(f"{RUN}/distill_all17_summary.txt", encoding="utf-8").read()

# 链 trace + 账本细节增强
d = json.load(open(f"{RUN}/sess_api_recon2_{TG}.json"))
won = json.dumps(d.get("chain_won") or {}, ensure_ascii=False)[:2500]
api_d = json.load(open(f"{RUN}/sess_api_api_{TG}.json"))
api_vulns = json.dumps(api_d.get("vulns") or [], ensure_ascii=False)[:1800]

prompt = f"""你是渗透战报蒸馏器。下面是多 agent 联动打靶 target.example.com（AI 换装站 lm-*.example.net / lm-*.example.org 多域 API 群，thinkphp 风格 REST + SPA）的复盘数据。把实战经验蒸馏成一张可复用的打法卡，供下回遇到同族靶（多子域 API 群/无鉴权 REST/换装站）直接照抄。

<复盘数据>
{summary}

<idor 满贯链完整 trace>
{won}

<api 兵账本细节（getpayrecord/update_order2 改单）>
{api_vulns}
</复盘数据>

输出卡格式（严格遵守，行首不留空格）：
[auto卡 distill_all17 target.example.com api]
symptom: <目标特征一句话：什么指纹/什么架构/什么 API 形态>
action:
- <type> @ <endpoint>: payload <具体 payload>（证据: <回显特征>）
...（按攻击链顺序排：侦察→IDOR 读取→IDOR 写→账户接管→SSRF→SQLi 否定结论，每行一条实证打法，payload 必须具体可抄）
- [此路不通] <实证过的否定结论，如 sqlmap 对某端点>
- 复用: <同族靶的通用打法路径一句话>

只输出卡本身，不要解释。"""

req = {"model": os.path.expanduser("~/bigdata/gguf_dl/endless-frontier_BigBang-v1-Q4_K_M.gguf"),
       "messages": [{"role": "user", "content": prompt}],
       "temperature": 0.3, "max_tokens": 16000, "stream": False}
import urllib.request
r = urllib.request.Request("http://127.0.0.1:18085/v1/chat/completions",
                           data=json.dumps(req).encode(), headers={"Content-Type": "application/json"})
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 本地直连不吃代理
_TMAP = {"recon": "idor", "侦察": "idor", "读取": "idor", "改单": "idor",
         "账户接管": "auth", "越权": "idor", "登录绕过": "auth"}
_KWS = ("idor", "auth", "ssrf", "sqli", "xss", "rce", "lfi", "xxe", "deser", "upload", "info")

def _norm_type(t):
    t = t.strip().lower()
    t = _TMAP.get(t, t)
    for k in _KWS:
        if k in t: return k
    return t.replace(" ", "") or "info"

def _norm_card(card):
    card = re.sub(r"^\s*```[\w-]*\s*$", "", card, flags=re.M).strip()  # 剥所有围栏行
    i = card.find("[auto卡")
    if i > 0: card = card[i:]  # 剥前置解释
    out = []
    for ln in card.splitlines():
        ln = ln.strip()
        m = re.match(r"-(?!\s*\[)([^@]+?)\s*@\s*(\S+)", ln)
        if m:  # "- <type> @ <ep>: payload …" → type 归一（endpoint 从 group(2) 原样保）
            ln = f"- {_norm_type(m.group(1))} @ {m.group(2)}{ln[m.end(2):]}"
        out.append(ln)
    return "\n".join(out)

out = json.loads(opener.open(r, timeout=600).read())
card = _norm_card(out["choices"][0]["message"]["content"])
assert card.startswith("[auto卡"), card[:80]
open(f"{RUN}/distill_all17_card.txt", "w", encoding="utf-8").write(card + "\n")
u = out.get("usage", {})
print(f"[usage] completion={u.get('completion_tokens')} prompt={u.get('prompt_tokens')} finish={out['choices'][0]['finish_reason']}")
print(card)
