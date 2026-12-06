#!/usr/bin/env python3
# pixiv 下载器：作品ID/收藏/排行榜 → 原图落盘（PHPSESSID 认证，走 0dcloud 代理）
# 用法：
#   pixiv_dl.py <作品ID...>              # 下载指定作品
#   pixiv_dl.py -b [页码]                # 下载自己收藏（新→旧）
#   pixiv_dl.py -r [day|week|month]      # 下载排行榜
import json
import os
import re
import sys
import time
import urllib.request

PHPSESSID = "118105852_Z24qMhMITRt1LteDTg6EYbnzSohTsrFA"
PROXY = {"http": "http://127.0.0.1:17891", "https": "http://127.0.0.1:17891"}
OUT = os.path.expanduser("~/Desktop/pixiv_dl")
HDRS = {
    "Cookie": "PHPSESSID=" + PHPSESSID,
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Referer": "https://www.pixiv.net/",
    "Accept": "application/json",
    "X-User-Id": PHPSESSID.split("_")[0],
}


def openu(url, hdrs=None, timeout=30):
    ph = urllib.request.ProxyHandler(PROXY)
    op = urllib.request.build_opener(ph)
    req = urllib.request.Request(url, headers={**HDRS, **(hdrs or {})})
    return op.open(req, timeout=timeout)


def get_json(url):
    with openu(url) as r:
        d = json.loads(r.read().decode())
    if d.get("error"):
        raise RuntimeError("api error: %s" % d.get("message"))
    return d["body"]


def illust_pages(pid):
    b = get_json("https://www.pixiv.net/ajax/illust/%s" % pid)
    if b.get("illustType") == 2:  # 动图：只下 zip 包不拆帧
        meta = get_json("https://www.pixiv.net/ajax/illust/%s/ugoira_meta" % pid)
        return [(meta["body"]["originalSrc"], None)]
    pages = get_json("https://www.pixiv.net/ajax/illust/%s/pages" % pid)
    return [(p["urls"]["original"], None) for p in pages]


def dl(url, dest, tries=3):
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        print("跳过(已有) %s" % os.path.basename(dest))
        return True
    for i in range(tries):
        try:
            with openu(url, {"Referer": "https://www.pixiv.net/"}) as r, open(dest + ".part", "wb") as f:
                while True:
                    b = r.read(1 << 16)
                    if not b:
                        break
                    f.write(b)
            os.replace(dest + ".part", dest)
            print("OK %s" % os.path.basename(dest))
            return True
        except Exception as e:
            print("重试%d %s: %s" % (i + 1, os.path.basename(dest), e))
            time.sleep(2 * (i + 1))
    return False


def save_illust(pid):
    try:
        b = get_json("https://www.pixiv.net/ajax/illust/%s" % pid)
    except Exception as e:
        print("作品 %s 拉取失败: %s" % (pid, e))
        return
    title = re.sub(r"[/\0-\x1f]", "_", b.get("title") or pid)
    user = re.sub(r"[/\0-\x1f]", "_", b.get("userName") or "unknown")
    d = os.path.join(OUT, user)
    os.makedirs(d, exist_ok=True)
    n = 0
    for i, (url, _) in enumerate(illust_pages(pid)):
        ext = os.path.splitext(url)[1] or ".jpg"
        dest = os.path.join(d, "%s_%s_p%d%s" % (pid, title, i, ext))
        if dl(url, dest):
            n += 1
    print("作品 %s [%s] 完成 %d 张 → %s" % (pid, title, n, d))


def bookmarks(page=1):
    uid = PHPSESSID.split("_")[0]
    b = get_json("https://www.pixiv.net/ajax/user/%s/illusts/bookmarks?tag=&limit=48&rest=show&offset=%d"
                 % (uid, (page - 1) * 48))
    return [w["id"] for w in b.get("works", [])]


def ranking(mode="day"):
    b = get_json("https://www.pixiv.net/ranking.php?mode=%s&content=all&p=1&format=json" % mode)
    return [i["illust_id"] for i in b.get("contents", [])]


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return
    if args[0] == "-b":
        ids = bookmarks(int(args[1]) if len(args) > 1 else 1)
    elif args[0] == "-r":
        ids = ranking(args[1] if len(args) > 1 else "day")
    else:
        ids = [a for a in args if a.isdigit()]
    print("待下 %d 个作品" % len(ids))
    for pid in ids:
        save_illust(pid)
        time.sleep(1.5)


if __name__ == "__main__":
    main()
