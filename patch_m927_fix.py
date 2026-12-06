#!/usr/bin/env python3
"""修复 patch_m 引入的坏行：r"..." 里字符类含裸双引号截断字符串 → 改 \x27/\x22 转义。"""
import os

P = os.path.expanduser("~/lrn/ai/attack.py")
src = open(P, encoding="utf-8").read()

bad = '''    if re.search(r"(?i)(sleep\\(\\d|benchmark\\(|union[ +]+select|["'] ?or ?["']?1|and ?1=1|-- -|#%23|\\b461\\b)", round_sum):'''
good = '''    if re.search(r"(?i)(sleep\\(\\d|benchmark\\(|union[ +]+select|\\x27 ?or ?\\x27?1|and ?1=1|-- -|\\b461\\b)", round_sum):'''
assert src.count(bad) == 1, src.count(bad)
src = src.replace(bad, good)

open(P + ".new", "w", encoding="utf-8").write(src)
os.replace(P + ".new", P)
print("fix OK")
