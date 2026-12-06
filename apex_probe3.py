#!/usr/bin/env python3
"""从 APEX_DEBUG 抓 attack r02 真实 prompt，离线单发重放 3 次：确定性毒 prompt 还是随机采样。"""
import json, re, sys, time, urllib.request

log = open("/tmp/apex_raw_re4.log", encoding="utf-8").read()
blocks = re.findall(r"===== PROMPT \(attempt 0\) =====\n(.*?)\n===== RAW =====\n(.*?)(?=\n===== PROMPT|\Z)", log, re.S)
print(f"抓到 {len(blocks)} 块")
# 取第 2 块（r02 的 prompt，第 1 块是 r01）
prompt = blocks[1][0]
prev_raw = blocks[1][1]
print(f"r02 prompt len={len(prompt)}  战场原始输出前200: {prev_raw[:200]!r}\n")

def gen(tag):
    payload = {"model": "apex-g4:26b", "prompt": prompt, "stream": False, "raw": True,
               "options": {"num_predict": 1024, "num_ctx": 32768, "temperature": 0.2}}
    req = urllib.request.Request("http://localhost:11434/api/generate", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    out = json.load(urllib.request.urlopen(req, timeout=900)).get("response", "")
    ok = "<|tool_call>" in out
    print(f"[{tag}] {time.time()-t0:.0f}s len={len(out)} tool_call={ok}")
    if not ok:
        print("  >>>", out[:250].replace(chr(10), " "))
    return ok

r = [gen(f"rep{i+1}") for i in range(3)]
print(f"\n{sum(r)}/3 出调")
# 附：同一 prompt 提高温度再打一次对照
