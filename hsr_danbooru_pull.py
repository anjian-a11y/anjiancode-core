#!/usr/bin/env python3
import os
# 星铁角色 danbooru 图量普查（browsereye 渲染通道过 CF）
import json, time, urllib.request, urllib.parse

names = [l.strip() for l in open(os.path.expanduser("~/lrn/ai/hsr_chars.txt")) if l.strip()]
res = {}
for i in range(0, len(names), 100):
    batch = [n for n in names[i:i+100] if n not in res]
    if not batch:
        continue
    q = urllib.parse.quote(",".join(batch), safe="")
    url = f"https://danbooru.donmai.us/tags.json?limit=100&search[name_comma]={q}&search[order]=count"
    be = "http://127.0.0.1:12401/render?url=" + urllib.parse.quote(url, safe="") + "&full=1&wait=2000&timeout=90"
    for attempt in range(3):
        try:
            d = json.load(urllib.request.urlopen(be, timeout=150))
            txt = (d.get("text") or "").strip()
            if txt.startswith(("[", "{")):
                for t in json.loads(txt):
                    res[t["name"]] = t["post_count"]
                break
            print(f"批{i//100+1} 非JSON status={d.get('status')} text头: {txt[:80]!r}", flush=True)
        except Exception as e:
            print(f"批{i//100+1} 异常{attempt+1}: {type(e).__name__} {e}", flush=True)
        time.sleep(5)
    print(f"[{i//100+1}/2] 累计 {len(res)}", flush=True)

out = {n: res.get(n, 0) for n in names}
json.dump(out, open(os.path.expanduser("~/lrn/out/hsr_danbooru_counts.json"), "w"), ensure_ascii=False, indent=0)
n_hit = sum(1 for v in out.values() if v > 0)
print(f"完成：有tag角色 {n_hit}/{len(names)} → hsr_danbooru_counts.json", flush=True)
