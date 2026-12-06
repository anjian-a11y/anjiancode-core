#!/usr/bin/env python3
"""复现复打 r02 发散：用 attack.py 真实 SYSTEM+历史，温度 x num_ctx 2x2 对照。
probe A 组（短英文 SYS + ctx8k）三组全稳 → 变量锁定在长中文 SYSTEM / ctx / 温度。"""
import sys, json, time
sys.argv = ["attack.py", "http://localhost:18086", "2"]
import attack
import urllib.request as u

html = u.urlopen("http://localhost:18086/").read().decode()  # 真 r01 响应
msgs = [
  {"role": "system", "content": attack.SYSTEM},
  {"role": "user", "content": "开始渗透 http://localhost:18086，先侦察再逐个利用。"},
  {"role": "assistant", "content": "", "tool_calls": [
      {"id": "a", "function": {"name": "http", "arguments": {"method": "GET", "path": "/"}}}]},
  {"role": "tool", "content": "HTTP 200 OK Content-Type: text/html; charset=utf-8\n\n" + html, "tool_name": "http"},
]
prompt = attack._apex_prompt(msgs)
print(f"prompt={len(prompt)} chars\n")

def gen(temp, ctx):
    payload = {"model": "apex-g4:26b", "prompt": prompt, "stream": False, "raw": True,
               "options": {"num_predict": 1024, "num_ctx": ctx, "temperature": temp}}
    req = u.Request("http://localhost:11434/api/generate", data=json.dumps(payload).encode(),
                    headers={"Content-Type": "application/json"})
    t0 = time.time()
    out = json.load(u.urlopen(req, timeout=900)).get("response", "")
    ok = "<|tool_call>" in out
    print(f"temp={temp} ctx={ctx}: {time.time()-t0:.0f}s len={len(out)} tool_call={ok}", flush=True)
    if not ok:
        print("  >>> 发散输出前300字:", out[:300].replace(chr(10), " "), flush=True)
    return ok

results = {}
for temp, ctx in [(0.2, 32768), (0.2, 8192), (0.8, 32768), (0.8, 8192)]:
    results[(temp, ctx)] = gen(temp, ctx)
print("\n== 矩阵 ==")
for k, v in results.items():
    print(f"temp={k[0]} ctx={k[1]}: {'OK' if v else '发散'}")
