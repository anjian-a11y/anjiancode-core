#!/usr/bin/env python3
"""skillbase 索引生成 + attack.py 检索源切换说明
用法: python3 skill_index.py   (skillbase 内容变化后重跑)
格式与 rag_index.txt 一致: \x00相对路径\n全文
"""
import os, time

SB = os.path.expanduser("~/lrn/ai/skillbase")
OUT = os.path.expanduser("~/lrn/ai/skill_index.txt")

t0 = time.time(); n = 0
with open(OUT, "w", encoding="utf-8") as out:
    for name in sorted(os.listdir(SB)):
        if not name.endswith(".md"): continue
        text = open(os.path.join(SB, name), encoding="utf-8").read(20000)
        out.write(f"\x00{name}\n{text}"); n += 1
print(f"skillbase 索引: {n} 张卡 -> {OUT} ({os.path.getsize(OUT)//1024}KB, {time.time()-t0:.1f}s)")
