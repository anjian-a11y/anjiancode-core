#!/usr/bin/env python3
"""补丁 92（夜班 g3）：_harm_grade rce 执行证据档。
有命令回显（id/whoami 输出特征）或 OOB 回连 JSON 实锤 → "P0-RCE"；
模型自称 rce 无执行证据 → 仍 "P0"。排序位 P0 < P0-RCE < P1（同档细分）。
消费者已核：grade 仅 attack.py 内部记账/排序消费，下游 report_mend/dashboard/harvest 不解析。"""
import os

P = os.path.expanduser("~/lrn/ai/attack.py")
src = open(P, encoding="utf-8").read()

o = '''    if vt in ("rce",) or any(w in e for w in ("root:", "admin true", "isadmin: true")):
        return "P0"
'''
n = '''    if vt in ("rce",) or any(w in e for w in ("root:", "admin true", "isadmin: true")):
        # 补丁 92（夜班 g3）：执行证据档——命令回显（id/whoami 特征）或 OOB 回连 JSON（"[oob] {"
        # 是 oob.py poll 命中行的固定前缀）实锤，区分于模型自称 rce；P0-RCE 与 P0 同级细分
        if any(w in e for w in ("uid=", "gid=", "nt authority", "www-data", "iis apppool", "[oob] {")):
            return "P0-RCE"
        return "P0"
'''
assert src.count(o) == 1, f"anchor matches {src.count(o)}"
src = src.replace(o, n)

tmp = P + ".new92"
open(tmp, "w", encoding="utf-8").write(src)
os.replace(tmp, P)
print("patch 92 applied")
