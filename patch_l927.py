#!/usr/bin/env python3
"""patch_l（0927 all17 场实锤）：同类 user 注入令新换旧——治周期令文堆积爆 ctx。

铁证：sess 解剖 25108 tok 超限，其中 budget:EXPLOIT-SWITCH ×5 条（1180 字/条，内容 95% 相同）
+ RAG battle-hint 卡 ×4 条（~1600 字/条）重复常驻 ≈12000 字符纯冗余；4xx 手术在 978s 触发
但 timeout 1000s 先杀，没跑完。周期性指令旧版过期即无价值——注入同类新令时就地回收旧令。
priority 系/人工指令不受影响（前缀 "[battle-hint]" 不匹配 "[battle-hint priority]"）。"""
import os

P = os.path.expanduser("~/lrn/ai/attack.py")
src = open(P, encoding="utf-8").read()

def rep(old, new):
    global src
    n = src.count(old)
    assert n == 1, f"anchor x{n} (expect 1): {old[:70]!r}"
    src = src.replace(old, new)

# 1) helper：放 _budget_tick 上方（_hint_inject 之后）
rep("""def _budget_tick(i, messages, names, found, need):""",
    '''def _inject_swap(messages, content, *prefixes):
    """同类周期令新换旧（0927 all17 场 sess 解剖实锤：EXPLOIT 强切 ×5 + RAG 卡 ×4 重复常驻
    ~12k 字符≈4000 tok 顶爆 24576 ctx；4xx 手术 978s 才触发、timeout 1000s 先杀没跑完）。
    周期性指令（budget: 相位令 / battle-hint 知识卡）旧版过期即无价值——同前缀就地回收再顶新。
    priority 系/人工指令不收："[battle-hint priority]" 不匹配前缀 "[battle-hint]"。"""
    if prefixes:
        messages[:] = [m for m in messages
                       if not (isinstance(m, dict) and m.get("role") == "user"
                               and str(m.get("content") or "").startswith(prefixes))]
    messages.append({"role": "user", "content": content})


def _budget_tick(i, messages, names, found, need):''')

# 2) budget 三令换 _inject_swap（EXPLOIT 多连发是堆积主源；VERIFY/WRAP 相位互斥，新相位换旧相位合理）
rep('''        messages.append({"role": "user", "content":
            f"[budget:EXPLOIT-SWITCH #{_TEV['bud_ex']}] Recon budget spent''',
    '''        _inject_swap(messages,
            f"[budget:EXPLOIT-SWITCH #{_TEV['bud_ex']}] Recon budget spent''')
rep('''              "rounds_out deaths happen."})''',
    '''              "rounds_out deaths happen.", "[budget:")''')

rep('''        messages.append({"role": "user", "content":
            "[budget:VERIFY-SWITCH] Findings are in hand''',
    '''        _inject_swap(messages,
            "[budget:VERIFY-SWITCH] Findings are in hand''')
rep('''            "at time-up are worth nothing."})''',
    '''            "at time-up are worth nothing.", "[budget:")''')

rep('''        messages.append({"role": "user", "content":
            f"[budget:WRAP] {i}/{MAX_ROUNDS} rounds''',
    '''        _inject_swap(messages,
            f"[budget:WRAP] {i}/{MAX_ROUNDS} rounds''')
rep('''            "harvest note, not more rounds." + dtxt})''',
    '''            "harvest note, not more rounds." + dtxt, "[budget:")''')

# 3) RAG battle-hint 卡换旧
rep('''                if h:
                    messages.append({"role": "user", "content": h})''',
    '''                if h:
                    _inject_swap(messages, h, "[battle-hint]")''')

open(P + ".new", "w", encoding="utf-8").write(src)
os.replace(P + ".new", P)
print("patch_l OK: helper + budget x3 + rag hint -> _inject_swap")
