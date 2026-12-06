#!/usr/bin/env python3
"""patch_o（0927 第五场 r34-36 实证）：sqlmap/sqli_probe 触发率提升。
数据：r34 首发手打 → r35 计数到 2 卡才出 → r36 切 sqlmap，浪费 2 轮 ~100s；
且内建 sqli_probe/sqli_auto（一发三判）整场没被调过——工具在 system prompt 躺着，
EXPLOIT 令只教 payload 原语不教工具规范。
改两处：① 盲注卡阈值 >=2 → >=1（首发手打/461 即出卡）② EXPLOIT-SWITCH 令加武器调用规范行。"""
import os

P = os.path.expanduser("~/lrn/ai/attack.py")
src = open(P, encoding="utf-8").read()

a = '''    if _rag.get("sqli_probe", 0) >= 2 and "blind-shell" not in _rag["seen"]:'''
b = '''    if _rag.get("sqli_probe", 0) >= 1 and "blind-shell" not in _rag["seen"]:  # 0927 patch_o：2→1，首发手打即纠偏'''
assert src.count(a) == 1, f"anchor1 x{src.count(a)}"
src = src.replace(a, b)

a2 = '''            + "STOP discovering paths and FIRE payloads NOW: POST crafted JSON to JSON-speaking endpoints "'''
b2 = ('''            + "STOP discovering paths and FIRE payloads NOW — WEAPON LADDER for injection surfaces: "\n'''
      '''              "call sqli_probe/sqli_auto tool FIRST (one call = error/bool/time triple verdict on the param), "\n'''
      '''              "escalate CONFIRMED points with sqlmap (python3 ~/lrn/tools/sqlmap/sqlmap.py -u 'URL' --batch "\n'''
      '''              "--tamper=space2comment,between for WAF 461); NEVER hand-fire one payload per round. "\n'''
      '''              "POST crafted JSON to JSON-speaking endpoints "''')
assert src.count(a2) == 1, f"anchor2 x{src.count(a2)}"
src = src.replace(a2, b2)

open(P + ".new", "w", encoding="utf-8").write(src)
os.replace(P + ".new", P)
os.chmod(P, 0o444)
print("patch_o done: threshold 2->1, EXPLOIT weapon ladder")
