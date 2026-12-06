#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
通用定时爬虫 (纯标准库, 无第三方依赖)
用法:
  python3 web_scraper.py --url https://www.bilibili.com --once
  python3 web_scraper.py --url https://www.bilibili.com --daemon --hour 3 --minute 0
  python3 web_scraper.py --url https://www.bilibili.com --daemon --every 60
选项:
  --selector   CSS 类选择器: a / #id / .class / tag.class / tag#id / tag .class
  --keyword    只保留含该关键词的行
  --show       打印提取文本(前 5000 字符)
输出:
  ~/lrn/ai/scraper_out/<domain>_<ts>.html  原始 HTML
  ~/lrn/ai/scraper_out/<domain>_<ts>.txt   提取文本
  ~/lrn/ai/scraper.log                     运行日志
"""
import argparse
import hashlib
import os
import re
import signal
import sys
import time
from datetime import datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urlparse
from urllib.request import Request, urlopen, build_opener, ProxyHandler

PROXY = "http://127.0.0.1:17891"   # 本机默认代理; 设为 "" 直连
OUT_DIR = os.path.expanduser("~/lrn/ai/scraper_out")
LOG = os.path.expanduser("~/lrn/ai/scraper.log")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
VOID_TAGS = {"br", "img", "hr", "input", "meta", "link", "source", "track",
             "wbr", "area", "base", "col", "embed", "param"}
MAX_DAILY_RETRIES = 3   # daily 模式连续失败上限
MAX_BACKOFF = 3600      # 最大退避秒 (1 小时)


def log(msg):
    line = "[{}] {}".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def fetch(url, timeout):
    req = Request(url, headers={"User-Agent": UA,
                                "Accept-Language": "zh-CN,zh;q=0.9"})
    if PROXY:
        return build_opener(ProxyHandler({"http": PROXY, "https": PROXY})).open(req, timeout=timeout).read()
    return urlopen(req, timeout=timeout).read()


class TextExtractor(HTMLParser):
    """按简单 CSS 类选择器从 HTML 提取文本:
    tag / #id / .class / tag.class / tag#id / tag .class (后代)
    无选择器: 整页(排除 script/style/noscript/template)
    用法: ex.feed(html_str) 后 ex.text()"""

    SKIP = {"script", "style", "noscript", "template"}

    def __init__(self, selector):
        super().__init__(convert_charrefs=True)
        s = (selector or "").strip()
        self.parts = []
        self.in_target = False
        self.depth = 0
        self.skip_depth = 0
        self.buf = []
        self.anc_stack = []
        if not s:
            self.mode = "all"
            return
        parts = s.split()
        if len(parts) == 1:
            self.mode = "exact"
            self.tag, self.id, self.cls = self._parse_one(parts[0])
        elif len(parts) == 2:
            self.mode = "desc"
            self.anc = self._parse_one(parts[0])
            self.tag, self.id, self.cls = self._parse_one(parts[1])
        else:
            raise ValueError("unsupported selector: %r" % s)

    @staticmethod
    def _parse_one(s):
        m = re.match(r"^([a-zA-Z][a-zA-Z0-9-]*)?(#([\w-]+)|\.([\w-]+))?$", s)
        if not m:
            raise ValueError("bad selector part: %r" % s)
        return m.group(1), m.group(3), m.group(4)

    def _match(self, tag, attrs, sel):
        tag_s, id_s, cls_s = sel
        a = {}
        for k, v in attrs:
            if v is None:
                v = ""
            elif not isinstance(v, str):
                v = " ".join(v)
            a[k.lower()] = v
        if tag_s and tag.lower() != tag_s:
            return False
        if id_s and a.get("id") != id_s:
            return False
        if cls_s and cls_s not in a.get("class", "").split():
            return False
        return True

    def handle_starttag(self, tag, attrs):
        if self.mode == "all":
            if tag in self.SKIP:
                self.skip_depth += 1
            return
        if self.mode == "desc":
            if tag.lower() not in VOID_TAGS:
                self.anc_stack.append(self._match(tag, attrs, self.anc))
        if self.in_target:
            if tag.lower() not in VOID_TAGS:
                self.depth += 1
        elif self._match(tag, attrs, (self.tag, self.id, self.cls)) and (self.mode != "desc" or any(self.anc_stack)):
            self.in_target = True
            self.depth = 1
            self.buf = []

    def handle_endtag(self, tag):
        if self.mode == "desc":
            if self.anc_stack:
                self.anc_stack.pop()
        if self.in_target:
            self.depth -= 1
            if self.depth == 0:
                self.in_target = False
                self.parts.append("".join(self.buf))
                self.buf = []
        if self.mode == "all" and tag in self.SKIP:
            self.skip_depth -= 1

    def handle_data(self, data):
        if self.mode == "all":
            if self.skip_depth == 0 and data.strip():
                self.parts.append(data)
        elif self.in_target:
            self.buf.append(data)

    def text(self):
        txt = "\n".join(self.parts)
        txt = re.sub(r"[ \t]+", " ", txt)
        txt = re.sub(r"\n{3,}", "\n\n", txt)
        return txt.strip()


def scrape_once(url, selector, keyword, timeout):
    site = urlparse(url).netloc or "site"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(OUT_DIR, exist_ok=True)
    raw = fetch(url, timeout)
    html_path = os.path.join(OUT_DIR, "%s_%s.html" % (site, ts))
    with open(html_path, "wb") as f:
        f.write(raw)
    ex = TextExtractor(selector)
    ex.feed(raw.decode("utf-8", errors="replace"))
    text = ex.text()
    if keyword:
        kw = keyword.lower()
        text = "\n".join(l for l in text.splitlines() if kw in l.lower())
    txt_path = os.path.join(OUT_DIR, "%s_%s.txt" % (site, ts))
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(text)
    log("OK %s -> %s (%d B), text %d chars" % (url, html_path, len(raw), len(text)))
    return html_path, txt_path, text


def sleep_to(t):
    while True:
        n = (t - datetime.now()).total_seconds()
        if n <= 0:
            return
        time.sleep(min(n, 30))


def next_run(h, m):
    t = datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
    if t <= datetime.now():
        t += timedelta(days=1)
    return t


def pid_lock(url):
    h = hashlib.md5(url.encode()).hexdigest()[:8]
    lock_file = os.path.join(OUT_DIR, ".lock_%s" % h)
    os.makedirs(OUT_DIR, exist_ok=True)
    if os.path.exists(lock_file):
        try:
            pid = int(open(lock_file).read().strip())
            os.kill(pid, 0)  # 检查进程是否活着
            log("another daemon running (pid=%d) for %s, exiting" % (pid, url))
            sys.exit(1)
        except (ProcessLookupError, ValueError, OSError):
            pass  # 进程已死或文件损坏，可写锁
    with open(lock_file, "w") as f:
        f.write(str(os.getpid()))
    return lock_file


def release_lock(lock_file):
    try:
        os.unlink(lock_file)
    except OSError:
        pass


def daemon(url, selector, keyword, timeout, hour, minute, every):
    lock_file = pid_lock(url)
    log("daemon start url=%s every=%s at=%s:%s pid=%d" % (url, every, hour, minute, os.getpid()))

    def _cleanup(signum, frame):
        release_lock(lock_file)
        sys.exit(0)

    signal.signal(signal.SIGTERM, _cleanup)
    signal.signal(signal.SIGINT, _cleanup)

    backoff = 60
    consecutive_fails = 0

    while True:
        try:
            if every is not None:
                scrape_once(url, selector, keyword, timeout)
                log("next run in %d minutes" % every)
                consecutive_fails = 0
                backoff = 60
                time.sleep(every * 60)
            else:
                t = next_run(hour, minute)
                log("next run at %s" % t.strftime("%Y-%m-%d %H:%M:%S"))
                sleep_to(t)
                # daily 模式: 到点后尝试抓取, 失败则指数退避重试直到当天放弃
                while True:
                    try:
                        scrape_once(url, selector, keyword, timeout)
                        break
                    except Exception as e:
                        consecutive_fails += 1
                        backoff = min(backoff * 2, MAX_BACKOFF)
                        log("ERROR %r (fail #%d), retry in %ds" % (e, consecutive_fails, backoff))
                        if consecutive_fails >= MAX_DAILY_RETRIES:
                            log("daily mode: %d consecutive failures, giving up today" % consecutive_fails)
                            break
                        time.sleep(backoff)
        except KeyboardInterrupt:
            log("daemon stopped")
            break
        except Exception as e:
            consecutive_fails += 1
            backoff = min(backoff * 2, MAX_BACKOFF)
            log("ERROR %r (fail #%d), retry in %ds" % (e, consecutive_fails, backoff))
            time.sleep(backoff)

    release_lock(lock_file)
    log("daemon stopped")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="generic scheduled web scraper")
    ap.add_argument("--url", required=True)
    ap.add_argument("--selector", default="")
    ap.add_argument("--keyword", default="")
    ap.add_argument("--timeout", type=int, default=15)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--daemon", action="store_true")
    ap.add_argument("--hour", type=int)
    ap.add_argument("--minute", type=int)
    ap.add_argument("--every", type=int, help="every N minutes")
    ap.add_argument("--show", action="store_true", help="print extracted text (first 5000 chars)")
    args = ap.parse_args()
    if not (args.once or args.daemon):
        ap.error("need --once or --daemon")
    if args.daemon and not args.every and (args.hour is None or args.minute is None):
        ap.error("--daemon needs --hour/--minute or --every")
    if args.daemon:
        daemon(args.url, args.selector, args.keyword, args.timeout,
               args.hour, args.minute, args.every)
    else:
        h, t, txt = scrape_once(args.url, args.selector, args.keyword, args.timeout)
        if args.show:
            print(txt[:5000])
        log("done: %s / %s" % (h, t))
