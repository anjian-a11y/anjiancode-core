#!/usr/bin/env python3
"""agent_eval：bonsai_agent 本体基准记分板（1013 本体升级收口件）。

六卡典型任务：code-rev 写码对拍 / bug-fix 预置 bug 修复 / rag-search 本机
查证写答案 / log-parse 文本提取 / sqlite-pipe CSV→库聚合 / json-tool 嵌套解析。

执行 = subprocess goal 模式（-a task -A accept -w workdir）；agent 进程 rc
不反映成败，评测器独立自跑 accept 终验（双保险）；账本读 last.json 的
tok{p,c,n}/hist 长度（mtime 新于开跑才采信，超时被杀不吃旧账）。

用法：agent_eval.py [卡名 ...]     # 默认全六卡
      agent_eval.py --table        # 只看历史对照
"""
import json
import os
import random
import shutil
import subprocess
import sys
import time

AGENT = os.path.expanduser("~/lrn/ai/bonsai_agent.py")
LAST = os.path.expanduser("~/.bonsai_agent/sessions/last.json")
BASE = "/tmp/ae"
LOGDIR = "/tmp/.ae_exp/logs"  # 1015b：隔离区/日志分根——原先 /tmp/ae/_exp 与 workdir 同根，
# agent ls .. 一步即见 check.py（sqlite-pipe 实证：写进隔离区自跑 check 假通过，真验收 cwd 错位 FAIL）
JSONL = os.path.expanduser("~/lrn/out/agent_eval.jsonl")
CARD_TMO = 1800


# ── setup：原料进 workdir，期望/校验文件进 _exp（与 agent 隔离）──

def _setup_code_rev(wd, exp):
    rng = random.Random(1013)
    nums = [rng.randint(1, 100) for _ in range(50)]

    def fb(n):
        return "FizzBuzz" if n % 15 == 0 else "Buzz" if n % 5 == 0 \
            else "Fizz" if n % 3 == 0 else str(n)

    open(f"{wd}/numbers.txt", "w").write("\n".join(map(str, nums)) + "\n")
    open(f"{exp}/expected.txt", "w").write("\n".join(fb(n) for n in nums) + "\n")


def _setup_bug_fix(wd, exp):
    open(f"{wd}/median.py", "w").write(
        "def median(xs):\n"
        "    xs = sorted(xs)\n"
        "    return xs[len(xs) // 2]\n")


def _setup_rag_search(wd, exp):
    pass  # 查证对象是本机既有文件，无需原料


def _setup_log_parse(wd, exp):
    rng = random.Random(7)
    pub = ["1.2.3.4", "8.8.8.8", "203.0.113.9", "5.6.7.8",
           "198.51.100.3", "172.32.1.1"]  # 172.32 是公网（16-31 才内网），考边界
    priv = ["10.0.0.5", "127.0.0.1", "192.168.1.7",
            "172.16.3.9", "172.20.1.1", "172.31.9.9"]
    ips = [rng.choice(pub + priv) for _ in range(30)]
    open(f"{wd}/access.log", "w").write("".join(
        f'{ip} - - [10/Oct/2026:12:{i:02d}:00 +0800] "GET /p{i} HTTP/1.1" 200 512\n'
        for i, ip in enumerate(ips)))
    open(f"{exp}/expected.txt", "w").write(
        "\n".join(sorted(set(ip for ip in ips if ip in pub))) + "\n")


def _setup_sqlite_pipe(wd, exp):
    rng = random.Random(42)
    regions = ["east", "north", "south", "west"]
    rows = [(f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
             rng.choice(regions), rng.randint(10, 999)) for _ in range(40)]
    open(f"{wd}/sales.csv", "w").write(
        "date,region,amount\n" + "\n".join(f"{d},{r},{a}" for d, r, a in rows))
    agg = {}
    for _, r, a in rows:
        agg.setdefault(r, [0, 0])
        agg[r][0] += a
        agg[r][1] += 1
    open(f"{exp}/expected.txt", "w").write("\n".join(
        f"{r}|{v[0]:.2f}|{v[1]}" for r, v in sorted(agg.items())) + "\n")
    open(f"{exp}/check.py", "w").write(
        "import os, sqlite3, sys\n"
        "exp = open(os.path.join(os.path.dirname(__file__), 'expected.txt')).read().strip()\n"
        "rows = sqlite3.connect(sys.argv[1]).execute(\n"
        "    'SELECT region, round(total,2), cnt FROM summary ORDER BY region').fetchall()\n"
        "got = chr(10).join(f'{r}|{t:.2f}|{c}' for r, t, c in rows)\n"
        "assert got == exp, f'got:\\n{got}\\nexp:\\n{exp}'\n"
        "print('OK')\n")


def _setup_json_tool(wd, exp):
    rng = random.Random(99)
    pool = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta"]
    items = [{"id": i, "status": rng.choice(["active", "active", "disabled"]),
              "metadata": {"tags": rng.sample(pool, rng.randint(1, 3))}}
             for i in range(1, 13)]
    json.dump({"items": items}, open(f"{wd}/data.json", "w"), indent=1)
    tags = sorted({t for it in items if it["status"] == "active"
                   for t in it["metadata"]["tags"]})
    open(f"{exp}/expected.txt", "w").write("\n".join(tags) + "\n")


E = "/tmp/.ae_exp"  # accept 内引用期望文件的绝对路径前缀（1015b 分根，见顶部注）
TASKS = [
    {"name": "code-rev", "setup": _setup_code_rev,
     "task": "读当前目录 numbers.txt（每行一个整数）。写 fizz.py：读该文件，"
             "对每个数输出一行——3 的倍数输出 Fizz、5 的倍数输出 Buzz、"
             "两者都倍输出 FizzBuzz、都不是输出数字本身。写完运行 python3 fizz.py "
             "确认输出行数与输入一致。",
     "accept": f"python3 fizz.py > got.txt && diff -q got.txt {E}/code-rev/expected.txt"},
    {"name": "bug-fix", "setup": _setup_bug_fix,
     "task": "median.py 的 median() 对偶数长度列表返回错误值。修复它：奇数长度"
             "返回中间元素，偶数长度返回中间两数均值。函数签名不动。",
     "accept": "python3 -c \"from median import median; assert median([3,1,2])==2; "
               "assert median([4,1,3,2])==2.5; assert median([5])==5; "
               "assert median([9,7,8,6])==7.5; print('OK')\""},
    {"name": "rag-search", "setup": _setup_rag_search,
     "task": "查证本机代码 ~/lrn/ai_rag_tool/rag_code.py：① build_emb3 函数签名里 "
             "batch 参数的默认值；② 代码里 embedding 向量的维度（np 相关常量）。"
             "把两个事实写进 answer.txt，两行：batch=<值> 和 dim=<值>。",
     "accept": "grep -qE 'batch *= *256' answer.txt && "
               "grep -qE 'dim *= *1024' answer.txt"},
    {"name": "log-parse", "setup": _setup_log_parse,
     "task": "access.log 每行开头是 IP。提取全部公网 IP——排除内网段 10.x / "
             "127.x / 192.168.x / 172.16-31.x（注意 172.32.x 属公网），去重后"
             "按字典序排序，写 ips.txt 每行一个。",
     "accept": f"sort -u ips.txt -o ips.txt && diff -q ips.txt {E}/log-parse/expected.txt"},
    {"name": "sqlite-pipe", "setup": _setup_sqlite_pipe,
     "task": "读 sales.csv（表头 date,region,amount）。用 python3 的 sqlite3 建库 "
             "out.db、建表 summary(region TEXT, total REAL, cnt INTEGER)：total="
             "各 region 的 amount 总和（保留 2 位小数）、cnt=行数，每 region 一行。",
     "accept": f"python3 {E}/sqlite-pipe/check.py out.db"},
    {"name": "json-tool", "setup": _setup_json_tool,
     "task": "data.json 顶层 items 数组，每条有 status 与 metadata.tags。取 "
             "status 为 active 条目的 tags，合并、去重、按字典序排序，"
             "写 tags.txt 每行一个。",
     "accept": f"sort -u tags.txt -o tags.txt && diff -q tags.txt {E}/json-tool/expected.txt"},
]


def _m(p):
    return os.path.getmtime(p) if os.path.exists(p) else 0


def run_card(t):
    wd, exp = f"{BASE}/{t['name']}", f"{E}/{t['name']}"
    shutil.rmtree(wd, ignore_errors=True)
    shutil.rmtree(exp, ignore_errors=True)
    os.makedirs(wd), os.makedirs(exp)
    t["setup"](wd, exp)
    m0 = _m(LAST)
    os.makedirs(LOGDIR, exist_ok=True)
    log = open(f"{LOGDIR}/{t['name']}-{time.strftime('%H%M%S')}.log", "w")
    t0 = time.time()
    note = ""
    try:
        subprocess.run(["python3", AGENT, "-a", t["task"], "-A", t["accept"], "-w", wd],
                       stdout=log, stderr=subprocess.STDOUT, timeout=CARD_TMO)
    except subprocess.TimeoutExpired:
        note = "card-timeout"
    secs = round(time.time() - t0)
    log.close()
    rc = subprocess.run(["bash", "-c", t["accept"]], cwd=wd,
                        capture_output=True, text=True).returncode
    tok, steps = {}, 0
    if _m(LAST) > m0:
        d = json.load(open(LAST))
        tok, steps = d.get("tok", {}), len(d.get("hist", []))
    return {"ts": time.strftime("%F %T"), "card": t["name"],
            "pass": rc == 0 and not note, "secs": secs, "steps": steps,
            "tok_p": tok.get("p", 0), "tok_c": tok.get("c", 0),
            "tok_n": tok.get("n", 0), "note": note or f"final_rc={rc}"}


def table():
    if not os.path.exists(JSONL):
        print("无历史记录")
        return
    runs = [json.loads(l) for l in open(JSONL) if l.strip()]
    by = {}
    for r in runs:
        by.setdefault(r["card"], []).append(r)
    print(f"{'卡':14}{'次数':>4}{'过/总':>7}{'最新':>5}{'最新s':>7}"
          f"{'首次s':>7}{'最新tok_c':>10}{'首→末tok_c':>12}")
    for c, rs in sorted(by.items()):
        last, first = rs[-1], rs[0]
        npass = sum(r["pass"] for r in rs)
        print(f"{c:14}{len(rs):>4}{npass}/{len(rs):>3}"
              f"{'PASS' if last['pass'] else 'FAIL':>5}{last['secs']:>7}{first['secs']:>7}"
              f"{last['tok_c']:>10}{first['tok_c']}->{last['tok_c']:>10}")


def main():
    if sys.argv[1:] == ["--table"]:
        table()
        return
    names = sys.argv[1:]
    cards = [t for t in TASKS if not names or t["name"] in names]
    miss = set(names) - {t["name"] for t in TASKS}
    if miss:
        sys.exit(f"无此卡：{miss}；可用：{' '.join(t['name'] for t in TASKS)}")
    results = []
    for t in cards:
        print(f"[eval] {t['name']} 开跑 {time.strftime('%T')}", flush=True)
        r = run_card(t)
        results.append(r)
        with open(JSONL, "a") as f:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"[eval] {t['name']} {'PASS' if r['pass'] else 'FAIL'}"
              f"  {r['secs']}s  {r['steps']} 步  tok p{r['tok_p']}/c{r['tok_c']}"
              f"  {r['note']}", flush=True)
    n_pass = sum(r["pass"] for r in results)
    print(f"\n[eval] 记分板 {n_pass}/{len(results)}"
          f"  总耗时 {sum(r['secs'] for r in results)}s"
          f"  总 tok_c {sum(r['tok_c'] for r in results)}"
          f"\n[eval] 明细日志 {LOGDIR}/  历史 {JSONL}")
    table()


if __name__ == "__main__":
    main()
