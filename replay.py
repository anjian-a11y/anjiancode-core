#!/usr/bin/env python3
"""0926 地基5（计划20 路线图 5/5）：攻击链一键重放——唯一直接打 D5，离线零成本。

数据源 = 地基2 toollog_<host>.jsonl（每调用 {r,name,args,out} 全量落盘，截断前的原文在案）。
形态 = 读侧独立脚本，attack.py 零改动。先有数据后有语法（计划 L806：跑出 10+ 条链再抽 DSL）。

用法：
  python replay.py <toollog.jsonl> --list                     # 全量清单（http 编号可重放 / shell 仅展示）
  python replay.py <toollog.jsonl> --run A:B <base>           # 当场重放第 A..B 条 http 调用（闭区间，共享 cookie jar）
  python replay.py <toollog.jsonl> --emit A:B <base> <out.py> # 生成独立可执行重放脚本（同款逻辑内嵌）
"""
import json
import sys
import urllib.error
import urllib.request
from http.cookiejar import CookieJar

TLS = 15  # 每请求超时秒


def load(path):
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return rows


def http_calls(rows):
    """可重放单位：name=http 且带 method/path，按 toollog 顺序编号。"""
    out = []
    for row in rows:
        if row.get("name") != "http":
            continue
        args = row.get("args") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                continue
        if args.get("method") and args.get("path"):
            out.append({"k": len(out) + 1, "r": row.get("r"), "args": args,
                        "out": row.get("out", "") if isinstance(row.get("out"), str) else ""})
    return out


def do_list(rows, calls):
    print(f"== {len(rows)} 行 toollog，{len(calls)} 条 http 可重放 ==")
    ki = 0
    for row in rows:
        r, name = row.get("r"), row.get("name")
        args = row.get("args") or {}
        if name == "http" and isinstance(args, dict) and args.get("method"):
            ki += 1
            print(f"  [{ki:3d}] r{r} {args.get('method'):6s} {args.get('path', '')[:80]} "
                  f"| {' '.join(str(row.get('out', ''))[:60].split())}")
        else:
            a = args.get("cmd") or args
            print(f"        r{r} {name}: {' '.join(str(a)[:60].split())}  (不可重放)")


def _mk_opener():
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):  # 对齐 http 工具：302 不自动跟随
            return None
    return urllib.request.build_opener(NoRedirect(), urllib.request.HTTPCookieProcessor(CookieJar()))


def fire(opener, base, args):
    url = args["path"] if str(args["path"]).startswith("http") else base.rstrip("/") + args["path"]
    req = urllib.request.Request(url, method=args["method"],
                                 data=(args.get("body") or "").encode() if args.get("body") else None)
    for k, v in (args.get("headers") or {}).items():
        req.add_header(k, v)
    try:
        resp = opener.open(req, timeout=TLS)
        body, code, hdrs = resp.read(200000).decode(errors="replace"), resp.status, dict(resp.headers)
    except urllib.error.HTTPError as e:
        body, code, hdrs = e.read(200000).decode(errors="replace"), e.code, dict(e.headers)
    except Exception as e:  # noqa: BLE001  重放要看到全貌：单条失败不断链
        return f"ERROR: {e}"
    setc = hdrs.get("Set-Cookie", "")
    loc = hdrs.get("Location", "")
    head = f"[{code}]{' set-cookie=' + setc if setc else ''}{' loc=' + loc if loc else ''}"
    return f"{head}\n{body[:400]}"


def run_chain(calls, a, b, base):
    sel = [c for c in calls if a <= c["k"] <= b]
    if not sel:
        print(f"区间 {a}:{b} 无 http 调用")
        return 1
    opener = _mk_opener()
    print(f"== 重放 {len(sel)} 条（{sel[0]['k']}..{sel[-1]['k']}）→ {base}，cookie jar 全链共享 ==")
    for c in sel:
        print(f"\n-- [{c['k']}] r{c['r']} {c['args']['method']} {c['args']['path']}")
        print("   " + fire(opener, base, c["args"]).replace("\n", "\n   "))
    return 0


def emit_chain(calls, a, b, base, outpy):
    sel = [c for c in calls if a <= c["k"] <= b]
    if not sel:
        print(f"区间 {a}:{b} 无 http 调用")
        return 1
    body = f'''#!/usr/bin/env python3
"""地基5 一键重放链：toollog 第 {a}..{b} 条 http 调用（{len(sel)} 步，cookie jar 共享）。
由 replay.py --emit 生成；离线零成本复现攻击链，响应与 toollog 原文人工对比。"""
import urllib.error
import urllib.request
from http.cookiejar import CookieJar

BASE = {base!r}
CALLS = {json.dumps([c["args"] for c in sel], ensure_ascii=False, indent=1)}
TLS = {TLS}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPCookieProcessor(CookieJar()))
for i, a in enumerate(CALLS, 1):
    url = a["path"] if a["path"].startswith("http") else BASE.rstrip("/") + a["path"]
    req = urllib.request.Request(url, method=a["method"],
                                 data=(a.get("body") or "").encode() if a.get("body") else None)
    for k, v in (a.get("headers") or {{}}).items():
        req.add_header(k, v)
    try:
        resp = opener.open(req, timeout=TLS)
        print(f"-- [{{i}}] {{a['method']}} {{a['path']}}\\n   [{{resp.status}}] {{resp.read(200000).decode(errors='replace')[:400]}}")
    except urllib.error.HTTPError as e:
        print(f"-- [{{i}}] {{a['method']}} {{a['path']}}\\n   [{{e.code}}] {{e.read(200000).decode(errors='replace')[:400]}}")
    except Exception as e:
        print(f"-- [{{i}}] {{a['method']}} {{a['path']}}\\n   ERROR: {{e}}")
'''
    with open(outpy, "w", encoding="utf-8") as f:
        f.write(body)
    print(f"== 已生成 {outpy}（{len(sel)} 步）→ python3 {outpy} 复现 ==")
    return 0


def main():
    if len(sys.argv) < 3 or sys.argv[2] == "--list" and len(sys.argv) != 3:
        print(__doc__)
        return 2 if len(sys.argv) < 3 else None
    rows = load(sys.argv[1])
    calls = http_calls(rows)
    mode = sys.argv[2]
    if mode == "--list":
        do_list(rows, calls)
        return 0
    try:
        a, b = sys.argv[3].split(":")
        a, b = int(a), int(b)
    except (IndexError, ValueError):
        print("区间格式 A:B，如 3:12")
        return 2
    if mode == "--run":
        if len(sys.argv) < 5:
            print("--run 需要 base，如 http://127.0.0.1:8080（toollog 文件名还原 host 不可靠，显式给）")
            return 2
        return run_chain(calls, a, b, sys.argv[4])
    if mode == "--emit":
        if len(sys.argv) < 6:
            print("--emit 需要 base 和输出脚本路径")
            return 2
        return emit_chain(calls, a, b, sys.argv[4], sys.argv[5])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main() or 0)
