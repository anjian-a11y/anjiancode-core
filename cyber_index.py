#!/usr/bin/env python3
"""CyberStrike 技能库精选索引：\x00 路径\n 正文 格式。
只收攻击方法论卡（attack-*、WEB/WSTG、*-postexploit 等），
排除合规字典（CIS_benchmarks/NIST/mitre_attack*）防稀释。"""
import os

SRC = os.path.expanduser("~/lrn/ai/cyberstrike/.cyberstrike/skill")
OUT = os.path.expanduser("~/lrn/ai/cyber_index.txt")
SKIP = {"CIS_benchmarks", "NIST", "mitre_attack", "mitre_attack_mobile", "mitre_attack_ics"}

n = 0
with open(OUT, "w", encoding="utf-8") as f:
    for top in sorted(os.listdir(SRC)):
        p = os.path.join(SRC, top)
        if not os.path.isdir(p) or top in SKIP:
            continue
        for root, _, files in os.walk(p):
            for fn in sorted(files):
                if not fn.endswith(".md"):
                    continue
                try:
                    text = open(os.path.join(root, fn), encoding="utf-8", errors="ignore").read()
                except Exception:
                    continue
                rel = "cyberstrike/" + os.path.relpath(os.path.join(root, fn), SRC)
                if fn == "SKILL.md":  # basename 全库同名无区分度，用目录名承载语义
                    rel = rel[: -len("/SKILL.md")]
                f.write("\x00" + rel + "\n" + text[:20000])
                n += 1
print(f"{n} cards -> {OUT} ({os.path.getsize(OUT)//1024} KB)")
