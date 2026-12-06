#!/usr/bin/env python3
# 抓取 PortSwigger Web Security Academy 教科书页 → rag/portswigger/*.md（供 rag_vec 收录）
# 只爬非 lab 的知识页（lab 页模板化，精华已在教科书正文）；跳过 certification 考试页。
import re, os, time, urllib.request, sys

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rag", "portswigger")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0 Safari/537.36"}
SITEMAP = "https://portswigger.net/sitemap.xml"

def fetch(url, n=3000000):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25).read(n).decode("utf-8", "replace")

def html_to_text(h):
    # 取 main 正文（站内正文都在 <main>），失败退回整页
    m = re.search(r"<main[^>]*>([\s\S]*)</main>", h)
    body = m.group(1) if m else h
    body = re.sub(r"<(script|style|svg|nav|aside|footer)[\s\S]*?</\1>", " ", body, flags=re.I)
    body = re.sub(r"<(h[1-4])[^>]*>", r"\n\n## ", body, flags=re.I)
    body = re.sub(r"</h[1-4]>", "\n", body, flags=re.I)
    body = re.sub(r"<li[^>]*>", "\n- ", body, flags=re.I)
    body = re.sub(r"<(p|div|tr|br|section|pre|ul|ol|table)[^>]*>", "\n", body, flags=re.I)
    body = re.sub(r"<code[^>]*>", "`", body, flags=re.I); body = body.replace("</code>", "`")
    body = re.sub(r"<[^>]+>", "", body)
    import html as _h
    body = _h.unescape(body)
    body = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]{2,}", " ", body))
    return body.strip()

def clean_dir():
    """剥掉每页头部导航/广告块（正文第一个 ## 标题之前），并清控制字符"""
    import glob, re as _re
    for p in glob.glob(os.path.join(OUT, "*.md")):
        body = open(p, encoding="utf-8", errors="ignore").read()
        title = body.splitlines()[0]  # 首行是 "# url" 源链接
        body = _re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", body)
        m = _re.search(r"^## .+$", body, flags=_re.M)  # 正文 h1/h2 起点在广告之后
        if m and m.start() > 200:
            body = body[m.start():]
        open(p, "w", encoding="utf-8").write(f"{title}\n\n{body}")
    print("[ps] cleaned")

def main():
    os.makedirs(OUT, exist_ok=True)
    xml = fetch(SITEMAP)
    urls = [u for u in re.findall(r"<loc>([^<]+)</loc>", xml)
            if "/web-security/" in u and "/lab" not in u and "/certification" not in u
            and "/all-materials" not in u and "/all-topics" not in u]
    print(f"[ps] 待抓 {len(urls)} 页", flush=True)
    ok = fail = 0
    for i, u in enumerate(urls):
        slug = u.split("portswigger.net/")[1].replace("/", "_") + ".md"
        dst = os.path.join(OUT, slug)
        if os.path.exists(dst):
            ok += 1; continue
        try:
            txt = html_to_text(fetch(u))
            if len(txt) < 500:
                print(f"  [skip 太短] {u}", flush=True); fail += 1; continue
            open(dst, "w", encoding="utf-8").write(f"# {u}\n\n{txt}")
            ok += 1
            if i % 10 == 0:
                print(f"  {i+1}/{len(urls)} ok={ok} {u}", flush=True)
        except Exception as e:
            print(f"  [ERR] {u}: {e}", flush=True); fail += 1
        time.sleep(0.4)  # 礼貌限速
    print(f"[ps] 完成 ok={ok} fail={fail} → {OUT}", flush=True)

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "clean":
        clean_dir()
    else:
        main()
