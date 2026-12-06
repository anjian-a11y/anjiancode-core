#!/usr/bin/env python3
import os
# 星铁角色 danbooru tag → 官方中文译名（bonsai 批译，断点备忘）→ out/hsr_char_xlate.json
import json, re, time, urllib.request

chars = [l.strip() for l in open(os.path.expanduser("~/lrn/ai/hsr_chars.txt")) if l.strip()]
MEMO = "/tmp/pxv_char_xlate.jsonl"
done = {}
try:
    for line in open(MEMO):
        if line.strip():
            d = json.loads(line)
            done[d["t"]] = d["zh"]
except FileNotFoundError:
    pass

def ask(msg, retry=2):
    req = urllib.request.Request(
        "http://127.0.0.1:18087/v1/chat/completions",
        json.dumps({"messages": [{"role": "user", "content": msg}],
                    "max_tokens": 3000, "temperature": 0.2,
                    "chat_template_kwargs": {"enable_thinking": False}}).encode(),
        {"Content-Type": "application/json"})
    for i in range(retry + 1):
        try:
            return json.load(urllib.request.urlopen(req, timeout=300))["choices"][0]["message"]["content"]
        except Exception:
            if i == retry:
                raise
            time.sleep(3)

memo = open(MEMO, "a")
B = 60
for bi in range(0, len(chars), B):
    todo = [c for c in chars[bi:bi + B] if c not in done]
    if not todo:
        continue
    listing = "\n".join(f"{i+1}. {c}" for i, c in enumerate(todo))
    out = ask(f"下面是崩坏：星穹铁道角色的 danbooru tag。按国服官方译名翻译成中文"
              f"（格式：角色名，皮肤名用「·」连接，如 firefly_(spring_missive)→流萤·春日信笺；"
              f" _(honkai: star_rail) 后缀一律不译）。严格每行一条「序号. 中文」，不要多余内容：\n{listing}")
    hit = {}
    for ln in out.split("\n"):
        m = re.match(r"\s*(\d+)[.、:：]\s*(.+)", ln.strip())
        if m and 1 <= int(m.group(1)) <= len(todo):
            zh = m.group(2).strip()[:24]
            if zh:
                hit[todo[int(m.group(1)) - 1]] = zh
    for c, zh in hit.items():
        done[c] = zh
        memo.write(json.dumps({"t": c, "zh": zh}, ensure_ascii=False) + "\n")
    memo.flush()
    print(f"[{bi//B+1}/{(len(chars)+B-1)//B}] 译 {len(hit)}/{len(todo)}", flush=True)
memo.close()

out = {c: done.get(c, "") for c in chars}
json.dump(out, open(os.path.expanduser("~/lrn/out/hsr_char_xlate.json"), "w"), ensure_ascii=False, indent=0)
print(f"→ hsr_char_xlate.json（未译 {sum(1 for v in out.values() if not v)}）", flush=True)
