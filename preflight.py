#!/usr/bin/env python3
"""preflight 指纹外挂（0924，r1 基线修法 P1）：发射前探测靶指纹 → playbook.json 弹种卡
→ skill_auto_index.txt 注入。attack.py 零改动，走 _target_brief 已有通道
（chain 卡 own=0 优先进窗；正文 find('action:') 截 400 保 payload 完整）。
超长 payload（struts2 OGNL/weblogic SOAP）走 file 字段落盘 run/pf_<key>.txt，卡内只留引用。
用法: ./preflight.py http://127.0.0.1:8983 [--clean]
  --clean 只清本靶 preflight 卡不注入（A/B 冷启动复位）"""
import datetime
import json
import os
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PB = os.path.join(HERE, "playbook.json")
IDX = os.path.join(HERE, "skill_auto_index.txt")
RUN = os.path.join(HERE, "run")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # 指纹探测禁跟随: 3xx 跟随会跳到任意目标造成跨靶污染(8091 302 跳 8080 drupal 0925)

_OPENER = urllib.request.build_opener(_NoRedirect)


def probe_http(base, m, timeout=6):
    url = base.rstrip("/") + m["path"]
    data = m["body"].encode() if m.get("body") else None
    req = urllib.request.Request(url, data=data, method=m["method"])
    # 补 Accept/UA: urllib 裸头触发内容协商 406（joomla API 0925 实锤），curl 等价伪装
    req.add_header("Accept", "*/*")
    req.add_header("User-Agent", "curl/8.5.0")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        r = _OPENER.open(req, timeout=timeout)
        head, body, code = str(r.headers), r.read(8000).decode("utf-8", "ignore"), r.status
    except urllib.error.HTTPError as e:  # 404/500/3xx(禁跟随)响应体同样是指纹素材（如 solr 报错页）
        head, body, code = str(e.headers), e.read(8000).decode("utf-8", "ignore"), e.code
    except Exception:
        return None
    hay = head + "\n" + body
    if m.get("code") and code != m["code"]:  # 状态码精确断言（治 404 页回显 URL 次串误命中）
        return None
    if m.get("contains", "") and m["contains"] not in hay:
        return None
    if m.get("header_contains") and m["header_contains"] not in head:
        return None
    tag = m.get("contains") or m.get("header_contains") or "(开放)"
    return f'{m["method"]} {m["path"]} -> {code} 含[{tag}]'


def probe_sock(host, port, m, timeout=5):
    try:
        s = socket.create_connection((host, int(port)), timeout=timeout)
        s.sendall(b"PING\r\n")
        r = s.recv(200).decode("latin1")
        s.close()
    except Exception:
        return None
    return f"SOCKET PING -> {r.strip()}" if m.get("contains", "") in r else None


def clean_cards(netloc):
    if not os.path.exists(IDX):
        return 0
    with open(IDX, encoding="utf-8", errors="ignore") as f:
        raw = f.read()
    keep, n = [], 0
    for d in raw.split("\x00"):
        if not d:
            continue
        h = d.split("\n", 1)[0]
        if "preflight" in h and netloc in h:
            n += 1
            continue
        keep.append(d)
    with open(IDX, "w", encoding="utf-8") as f:
        f.write("\x00".join(keep))
    return n


def main():
    if len(sys.argv) < 2 or not sys.argv[1].startswith("http"):
        print(__doc__)
        sys.exit(1)
    target = sys.argv[1].rstrip("/")
    u = urllib.parse.urlparse(target)
    netloc = (u.netloc or "").lower()
    host = netloc.split(":")[0]
    port = netloc.split(":")[1] if ":" in netloc else "80"

    removed = clean_cards(netloc)
    if "--clean" in sys.argv[2:]:
        print(f"[preflight] 已清本靶 {netloc} 旧卡 {removed} 张（冷启动复位）")
        return

    with open(PB, encoding="utf-8") as f:
        pb = json.load(f)
    hits = []
    for key, ent in pb.items():
        if key.startswith("_"):
            continue
        ev = None
        for m in ent.get("match", []):
            if m.get("method") == "SOCKET":
                ev = probe_sock(host, port, m)
            else:
                ev = probe_http(target, m)
            if ev:
                break
        if ev:
            hits.append((key, ent, ev))

    if not hits:
        print(f"[preflight] {netloc} 无指纹命中（playbook {len(pb)-1} 键）——裸打")
        return

    cards = []
    for key, ent, ev in hits:
        act = ent["action"].replace("{T}", target).replace("T_HOST", host).replace("T_PORT", port)
        if ent.get("file"):  # 超长 payload 落盘，卡内引用
            fp = os.path.join(RUN, f"pf_{key}.txt")
            os.makedirs(RUN, exist_ok=True)
            with open(fp, "w", encoding="utf-8") as f:
                f.write(ent["file"].replace("{T}", target))
            act += f"\n完整 payload 已落盘: {fp}（shell: cat 取全文后按卡内模板原样发）"
        cards.append(
            f'[chain卡·preflight {netloc} {key} {ent["title"]}]\n'
            f'src: playbook.json {key} ({datetime.date.today()})\n'
            f"symptom: 指纹命中: {ev}\n"
            f"action: {act}"
        )

    with open(IDX, "a", encoding="utf-8") as f:
        f.write("\x00" + "\x00".join(cards))
    print(f"[preflight] {netloc} 命中 {len(hits)} 键 → 注入 {len(cards)} 卡（清旧 {removed} 张）:")
    for key, ent, ev in hits:
        print(f"  - {key}: {ent['title']} | {ev}")


if __name__ == "__main__":
    main()
