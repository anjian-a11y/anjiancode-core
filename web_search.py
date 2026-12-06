#!/usr/bin/env python3
"""Bing 搜索 CLI：标题+URL+摘要，纯 stdout（bash 循环回灌友好）。
cn.bing.com 中国区直连免代理（2026-10-07 实测：DDG 判 bot 弃用；ensearch 国际版对
urllib 指纹风控只回垃圾，死路——国际结果需要时走 browsereye 真浏览器）。
用法：python3 web_search.py "query" [-n 5]
"""
import argparse, base64, html, http.cookiejar, re, sys, urllib.parse, urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0"

def unwrap(link):
    """bing.com/ck/a 跳转链解包：u=a1<base64url 真 URL>"""
    q = urllib.parse.urlparse(html.unescape(link)).query
    m = re.search(r"[?&]u=a1([A-Za-z0-9_-]+)", q)
    if not m:
        return link
    b = m.group(1)
    b += "=" * (-len(b) % 4)
    try:
        return base64.urlsafe_b64decode(b).decode("utf-8", "replace")
    except Exception:
        return link

def search(query, n):
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    op.addheaders = [("User-Agent", UA), ("Accept-Language", "zh-CN,zh;q=0.9,en;q=0.8")]
    url = ("https://cn.bing.com/search?q=" + urllib.parse.quote(query)
           + f"&count={max(n, 10)}")
    with op.open(url, timeout=20) as r:
        page = r.read().decode("utf-8", "replace")
    out = []
    for block in re.split(r'<li class="b_algo', page)[1:]:
        m = re.search(r"<h2[^>]*>\s*<a[^>]*href=['\"]([^'\"]+)['\"][^>]*>(.*?)</a>", block, re.S)
        if not m:
            continue
        title = html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
        link = unwrap(m.group(1))
        sm = re.search(r'class="b_lineclamp[23]"[^>]*>(.*?)</p>', block, re.S)
        snip = html.unescape(re.sub(r"<[^>]+>", "", sm.group(1))).strip() if sm else ""
        if title and link.startswith("http"):
            out.append((title, link, snip))
    return out[:n]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("-n", type=int, default=5)
    a = ap.parse_args()
    try:
        results = search(a.query, a.n)
    except Exception as e:
        sys.exit(f"[err] 搜索失败：{e}")
    if not results:
        sys.exit("[err] 0 结果（页面结构变了？curl 直看 cn.bing.com）")
    for i, (title, link, snip) in enumerate(results, 1):
        print(f"{i}. {title}\n   {link}")
        if snip:
            print(f"   {snip[:220]}")

if __name__ == "__main__":
    main()
