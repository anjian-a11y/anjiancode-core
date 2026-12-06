#!/usr/bin/env python3
"""proxy_guard.py — mihomo 出口保镖（单文件，stdlib 优先）。

已验证事实:
  - 9090 本机直连不走代理
  - GET http://127.0.0.1:9090/group/Proxy/delay?url=<urlencode探针>&timeout=5000
    返回扁平 JSON {"节点名":毫秒}，节点名可能含非 UTF-8 字节，解码 errors=replace
  - 当前选中查 GET http://127.0.0.1:9090/proxies/Proxy 的 "now" 字段
  - 切换 PUT http://127.0.0.1:9090/proxies/Proxy 体 {"name":"节点名"}
  - 探针 URL https://www.gstatic.com/generate_204

逻辑: 批量测延迟 -> 当前节点延迟 >800ms 或不在存活集 -> PUT 切到最快存活节点
每次运行落一行日志到 ~/Desktop/logs/proxy_guard.log
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:9090"
LOG = os.path.expanduser("~/Desktop/logs/proxy_guard.log")
DEFAULT_PROBE = "https://www.gstatic.com/generate_204"
_TOP_SENTINEL = object()


def get_json(url):
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def put_json(url, body):
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, method="PUT", data=data)
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def main():
    ap = argparse.ArgumentParser(description="mihomo 出口保镖")
    ap.add_argument("--threshold", type=int, default=800, help="切换阈值毫秒")
    ap.add_argument("--probe", default=DEFAULT_PROBE, help="探针 URL")
    ap.add_argument("--top", type=int, nargs="?", default=_TOP_SENTINEL,
                    help="报表模式：打印存活节点按延迟升序前 N 名（默认 10），不切换不写日志")
    ap.add_argument("--json", action="store_true",
                    help="与 --top 配合时输出 JSON 数组 [{rank,name,delay_ms}]")
    args = ap.parse_args()

    # 1. 批量测延迟
    delay_url = (
        f"{BASE}/group/Proxy/delay?url="
        + urllib.parse.quote(args.probe, safe="")
        + f"&timeout=5000"
    )
    delays = get_json(delay_url)
    # 存活集 = 延迟为有效数值且 <= timeout(5000)
    alive = {
        name: ms
        for name, ms in delays.items()
        if isinstance(ms, (int, float)) and 0 <= ms <= 5000
    }

    # 报表模式：只测不切不写，纯 stdout
    if args.top is not _TOP_SENTINEL:
        if args.top is None:
            args.top = 10
        ranked = sorted(alive.items(), key=lambda kv: kv[1])[: args.top]
        if args.json:
            print(
                json.dumps(
                    [
                        {"rank": i + 1, "name": name, "delay_ms": ms}
                        for i, (name, ms) in enumerate(ranked)
                    ]
                )
            )
        else:
            for i, (name, ms) in enumerate(ranked):
                print(f"{i + 1} {ms} {name}")
        return

    # 2. 当前选中
    now = get_json(f"{BASE}/proxies/Proxy")["now"]

    # 3. 判断是否切换
    switch = False
    if now not in alive:
        switch = True
    elif alive[now] > args.threshold:
        switch = True

    # 4. 最快存活节点
    if alive:
        fastest_name = min(alive, key=alive.get)
        fastest_ms = alive[fastest_name]
    else:
        fastest_name = None
        fastest_ms = None

    # 5. 切换
    if switch and fastest_name is not None and fastest_name != now:
        put_json(f"{BASE}/proxies/Proxy", {"name": fastest_name})

    # 6. 日志
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = (
        f"{ts} | 测前节点={now} | 存活数={len(alive)} | "
        f"最快={fastest_name} {fastest_ms}ms | 切换={switch}"
    )
    with open(LOG, "a", encoding="utf-8", errors="replace") as f:
        f.write(line + "\n")
    print(line)


if __name__ == "__main__":
    main()
