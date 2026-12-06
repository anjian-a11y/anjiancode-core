#!/usr/bin/env python3
"""fetch.py — agent 网页抓取工具：URL → 正文 markdown（1011 立，喂爬虫/查文档场景）。

管线：curl_cffi（chrome TLS 指纹，过 JA3 指纹封锁）→ 0dcloud 代理 →
html2text 转 md → 截断输出。--cf 换 cloudscraper（Cloudflare JS challenge 站），
--raw 不转 md 直接原文（API/JSON 响应）。非 HTML content-type 自动走 raw。

用法：
  python3 ~/lrn/ai/fetch.py <url> [--cf] [--raw] [--max N] [--noproxy]
"""

import argparse
import sys

PROXY = "http://127.0.0.1:17891"   # 0dcloud 混合端口
UA_IMPERSONATE = "chrome"


def fetch_cffi(url: str, proxies: dict | None) -> "object":
    from curl_cffi import requests
    return requests.get(url, impersonate=UA_IMPERSONATE,
                        proxies=proxies, timeout=30, allow_redirects=True)


def fetch_cf(url: str, proxies: dict | None) -> "object":
    import cloudscraper
    s = cloudscraper.create_scraper(
        browser={"browser": "chrome", "platform": "linux", "desktop": True})
    return s.get(url, proxies=proxies, timeout=60)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--cf", action="store_true", help="cloudscraper 路线（CF challenge 站）")
    ap.add_argument("--raw", action="store_true", help="不转 md，输出原文")
    ap.add_argument("--max", type=int, default=8000, help="输出字符上限（默认 8000）")
    ap.add_argument("--noproxy", action="store_true", help="不走 0dcloud 直连")
    a = ap.parse_args()

    proxies = None if a.noproxy else {"http": PROXY, "https": PROXY}
    getter = fetch_cf if a.cf else fetch_cffi
    try:
        r = getter(a.url, proxies)
    except Exception as e:
        print(f"[fetch 失败] {type(e).__name__}: {e}", file=sys.stderr)
        if not a.cf:
            print("[提示] 若站点有 Cloudflare 拦截，加 --cf 重试", file=sys.stderr)
        return 2

    ctype = r.headers.get("content-type", "")
    body = r.text if r.encoding else r.content.decode("utf-8", "replace")
    if a.raw or "html" not in ctype.lower():
        out = body
    else:
        import html2text
        h = html2text.HTML2Text()
        h.body_width = 0          # 不折行，代码块原样
        h.ignore_images = True
        out = h.handle(body).strip()

    if len(out) > a.max:
        out = out[:a.max] + f"\n\n[已截断，原 {len(out)} 字符，--max 调整]"
    print(f"[HTTP {r.status_code} | {ctype or '无 content-type'} | {len(body)}B]\n{out}")
    return 0 if r.status_code < 400 else 1


if __name__ == "__main__":
    sys.exit(main())
