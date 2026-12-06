#!/usr/bin/env python3
import os
# tag 中英对照：pxv_tag_xlate.py <全量.json 路径>
# 复算 tag 统计 → bonsai 批量翻译（索引对齐防漂移，逐批落备忘防断）→ tag中英对照.md
import json, re, sys, time, collections, urllib.request

src = sys.argv[1]
data = json.load(open(src))
rows = data["rows"]
base = src.rsplit(".", 1)[0].rsplit("_", 1)[0]
MEMO = os.path.expanduser("~/lrn/out/pxv_tag_xlate.jsonl")  # 1028 挪出 /tmp：易失目录重启清空，GUI 全空中文（pxv_gui/pxv_html 同步）

NEG_RE = re.compile(r"Negative prompt:\s*")
stat = collections.Counter()
for r in rows:
    desc = r["desc"] or ""
    m = NEG_RE.search(desc)
    cfg_m = re.search(r"(?:^|\n)((?:Steps|Denoising strength)[^\n]*)", desc)
    pos = desc[:m.start()] if m else (desc[:cfg_m.start()] if cfg_m else desc)
    pos = " ".join(ln for ln in pos.split("\n") if ln.strip() and not ln.startswith("生成信息"))
    pos = re.sub(r"<lora:[^>]*>", "", pos)
    for t in (x.strip() for x in pos.split(",")):
        if t:
            stat[t] += 1
tags = [t for t, _ in stat.most_common()]
CHARS = {l.strip().lower() for l in open(os.path.expanduser("~/lrn/ai/hsr_chars.txt")) if l.strip()}
n_char = sum(1 for t in tags if t.lower() in CHARS)
print(f"{len(tags)} 个 tag 待译（角色类 {n_char}）", flush=True)

# 断点备忘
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
B = 40
for bi in range(0, len(tags), B):
    batch = tags[bi:bi + B]
    todo = [t for t in batch if t not in done]
    if not todo:
        continue
    listing = "\n".join(f"{i+1}. {t}" for i, t in enumerate(todo))
    out = ask(f"把下面每个 SD 绘图 tag 翻译成简短中文画种术语（角色名/艺术家名按通行译名或保留原文），"
              f"严格每行一条输出「序号. 中文」，不要多余内容：\n{listing}")
    hit = {}
    for ln in out.split("\n"):
        m = re.match(r"\s*(\d+)[.、:：]\s*(.+)", ln.strip())
        if m and 1 <= int(m.group(1)) <= len(todo):
            zh = m.group(2).strip()[:30]
            if zh:
                hit[todo[int(m.group(1)) - 1]] = zh
    for t, zh in hit.items():
        done[t] = zh
        memo.write(json.dumps({"t": t, "zh": zh}, ensure_ascii=False) + "\n")
    memo.flush()
    print(f"[{bi//B+1}/{(len(tags)+B-1)//B}] 译 {len(hit)}/{len(todo)}", flush=True)
memo.close()

with open(f"{base}_tag中英对照.md", "w") as f:
    f.write(f"# pixiv 用户 {data['uid']} tag 中英对照（{len(tags)} 类）\n\n| tag | 次数 | 中文 |\n|---|---|---|\n")
    for t, n in stat.most_common():
        f.write(f"| {t} | {n} | {done.get(t, '')} |\n")
miss = sum(1 for t in tags if t not in done)
print(f"→ {base}_tag中英对照.md（未译 {miss}）", flush=True)
