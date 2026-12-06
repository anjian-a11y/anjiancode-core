#!/usr/bin/env python3
# pixiv 作品简介爬取（断点续传版）：pxv_desc.py <uid> [--hsr 只留星铁] [--ck PHPSESSID] [--out 路径]
# 简介字段是 description（caption 恒 None）；挂 0dcloud 代理
# 坑：未登录 profile/all 只回全年龄件（本例 5/119），R 系必须带 cookie 才见全量
# 断点续传：逐件 append 落 .jsonl，重跑自动跳过已抓；远端断连重试 3 次
import json, time, re, html, sys, os, urllib.request

UID = sys.argv[1]
HSR = "--hsr" in sys.argv
CK = sys.argv[sys.argv.index("--ck") + 1] if "--ck" in sys.argv else os.environ.get("PXV_CK")
out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else \
    f"~/lrn/out/pixiv_{UID}_{'hsr_' if HSR else ''}简介.md"
JSONL = out + ".jsonl"

px = urllib.request.ProxyHandler({"http": "http://127.0.0.1:17891", "https": "http://127.0.0.1:17891"})
op = urllib.request.build_opener(px)
op.addheaders = [("User-Agent", "Mozilla/5.0 (X11; Linux x86_64; rv:141.0) Gecko/20100101 Firefox/141.0")]
if CK:
    op.addheaders.append(("Cookie", CK if CK.startswith("PHPSESSID") else f"PHPSESSID={CK}"))

def get(url):
    for i in range(3):
        try:
            return json.load(op.open(url, timeout=30))["body"]
        except Exception:
            if i == 2:
                raise
            time.sleep(3 * (i + 1))

# 已抓续传
done = {}
if os.path.exists(JSONL):
    for line in open(JSONL):
        if line.strip():
            r = json.loads(line)
            done[r["id"]] = r
if done:
    print(f"[续传] 已有 {len(done)} 件", flush=True)

prof = get(f"https://www.pixiv.net/ajax/user/{UID}/profile/all")
ids = list(prof.get("illusts", {})) + list(prof.get("manga", {}))
print(f"{UID} 共 {len(ids)} 件（illusts {len(prof.get('illusts', {}))} + manga {len(prof.get('manga', {}))}），待抓 {len([i for i in ids if i not in done])}", flush=True)

rows, jf = [], open(JSONL, "a")
for iid in ids:
    if iid in done:
        rows.append(done[iid])
        continue
    d = get(f"https://www.pixiv.net/ajax/illust/{iid}")
    tags = [t["tag"] for t in d["tags"]["tags"]]
    if HSR and not any(("honkai: star rail" in t or "スターレイル" in t) for t in tags):
        print(f"{iid} {d['title']} —— 非星铁，跳过", flush=True)
        time.sleep(1.5)
        continue
    cap = html.unescape(re.sub(r"<br\s*/?>", "\n", d.get("description") or ""))
    cap = re.sub(r"<[^>]+>", "", cap).strip()
    r = {"id": iid, "title": d["title"], "tags": tags, "desc": cap}
    jf.write(json.dumps(r, ensure_ascii=False) + "\n")
    jf.flush()
    rows.append(r)
    print(f"[{len(rows)}/{len(ids)}] {iid} {d['title']} {len(cap)} 字", flush=True)
    time.sleep(1.5)
jf.close()

with open(out, "w") as f:
    f.write(f"# pixiv 用户 {UID}（{d['userName']}）作品简介（{'仅星铁' if HSR else '全部'}，共 {len(rows)}/{len(ids)} 件）\n\n")
    for r in rows:
        f.write(f"## {r['title']}（{r['id']}）\n\nhttps://www.pixiv.net/artworks/{r['id']}\n\n{r['desc'] or '（无简介）'}\n\n")
json.dump({"uid": UID, "total": len(ids), "rows": rows}, open(out.rsplit(".", 1)[0] + ".json", "w"), ensure_ascii=False, indent=1)
print(f"→ {out}（{len(rows)} 件）+ 同名 .json", flush=True)
