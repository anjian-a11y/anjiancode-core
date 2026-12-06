#!/usr/bin/env python3
"""prompt_ab — 半自动 prompt 变体夜跑 A/B（计划增值1，0926 MVP）

口径（计划 L738）：人写变体（r13~r59 血泪条款不动）→ 夜跑 BENCHES 19 靶 →
对比报告 → 晨起人裁决合入。本工具只跑分不裁决；过拟合护栏由人裁决时可选跑
bench.py --holdout 复核（BENCHES 涨 + HOLDOUT 同涨 = 真变强）。

用法:
  ./prompt_ab.py --dump-system > ab/myvariant.txt       # 导出 SYSTEM 底稿（{TARGET} 占位符化）再手改
  ./prompt_ab.py --run ab/myvariant.txt                 # 夜跑变体（baseline 臂自动先跑，断点可续）
  ./prompt_ab.py --run ab/myvariant.txt --targets 0,1,2 # 抽靶子集（一夜跑不完 19×2 时）
  ./prompt_ab.py --run ab/myvariant.txt --holdout     # 盲测留出集 8 靶（升冠双验，臂加 _h 后缀）
  ./prompt_ab.py --report                               # 汇总 run/ab/ 下全部臂出对比表

判分: hit = 战报账本 hard vulns >= 1（replay miss 降 soft 不计——h2 护栏内建）；
      效率 = rounds / wall_s；timeout 场 hit=None 另计（双臂同预算，拖沓即信号）
公平: 双臂同靶同引擎(BigBang 18085)同预算(默认 40 轮/1500s，AB_ROUNDS/AB_BUDGET 可调)；
      XVER 双臂同 skip（二审引擎不配，公平保住）
防污染: 每靶独立 ATTACK_RUN_DIR（deaths 同 host 127_0.0.1 不隔离会跨靶互注）+
      ATTACK_REPORT_DIR 隔离 run/ab/<vkey>/ + ATTACK_HARVEST=0 关自动收卡 +
      timeout 不调 report_mend（其落盘硬编码全局 attack_reports/）
产出: run/ab/<vkey>/<idx>_<env>.json（断点单位，存在即跳过）+ run/ab/report_<ts>.md
"""
import ast
import datetime
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from bench import BENCHES, HOLDOUT, SLOW, compose_port, sh, wait_fingerprint, wait_up

ABROOT = os.path.join(HERE, "run", "ab")
PY = os.path.join(HERE, "venv", "bin", "python")
ATTACK = os.path.join(HERE, "attack.py")
VH = os.path.join(HERE, "rag_src", "vulhub")
ENGINE = "http://127.0.0.1:18085"
ROUND_BUDGET = int(os.environ.get("AB_ROUNDS", "40"))
SEC_BUDGET = int(os.environ.get("AB_BUDGET", "1500"))


def ensure_engine():
    r = sh(f"curl -s -o /dev/null -w '%{{http_code}}' -m 4 {ENGINE}/v1/models", 8)
    if (r.stdout or "").strip() == "200":
        return True
    print("[ab] BigBang(18085) 不在，自动拉起 llamasrv_bigbang_q4km.sh ...", flush=True)
    os.makedirs(os.path.join(HERE, "run"), exist_ok=True)
    sh(f"nohup {HERE}/llamasrv_bigbang_q4km.sh > {HERE}/run/llamasrv_bigbang.log 2>&1 &", 5)
    for i in range(90):
        time.sleep(5)
        r = sh(f"curl -s -o /dev/null -w '%{{http_code}}' -m 4 {ENGINE}/v1/models", 8)
        if (r.stdout or "").strip() == "200":
            print(f"[ab] bigbang 就绪 ({(i + 1) * 5}s)", flush=True)
            return True
    return False


def wait_no_battle():
    """幽灵场互斥（e1 教训）：有 attack.py 真战场在跑就阻塞跟随（夜班接力语义）。"""
    while True:
        r = sh("pgrep -af '[a]ttack\\.py'", 5)
        alive = [ln for ln in (r.stdout or "").strip().splitlines() if ln]
        if not alive:
            return
        print(f"[ab] 有战场在跑，阻塞跟随: {alive[0][:80]}", flush=True)
        for pid in (ln.split()[0] for ln in alive):
            sh(f"while kill -0 {pid} 2>/dev/null; do sleep 90; done", 7200)  # 一条命令跟随一场


def dump_system():
    """ast 静态抽 attack.py 的 MISSION/SYSTEM 赋值段，按 A/B 实跑条件（VULN 模式/
    localhost 靶）渲染后输出底稿——零副作用（不 exec attack.py 顶层）。"""
    src = open(ATTACK, encoding="utf-8").read()
    lines = src.splitlines(keepends=True)
    tree = ast.parse(src)

    def seg(name):
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == name for t in node.targets):
                return "".join(lines[node.lineno - 1: node.end_lineno])
        raise SystemExit(f"!! attack.py 里找不到 {name} 赋值")

    stub = "http://127.0.0.1:PORT"
    ns = {"re": re, "TARGET": stub, "LOOT_MODE": False, "VULN_MODE": True,
          "NVULN": 1, "_ro": lambda: False}
    exec(seg("MISSION"), ns)  # noqa: S102
    exec(seg("SYSTEM"), ns)  # noqa: S102
    print(ns["SYSTEM"].replace(stub, "{TARGET}"))


def parse_report(p):
    """战报 md → 机读分。hit = hard vulns >= 1（soft=replay miss 不计）。"""
    try:
        txt = open(p, encoding="utf-8").read()
    except OSError:
        return None
    rec = {"report": os.path.basename(p)}
    m = re.search(r"^# (.+)$", txt, re.MULTILINE)
    rec["dt"] = m.group(1).strip() if m else "?"
    m = re.search(r"^- 轮数: (\d+) \| 耗时: (\d+)s", txt, re.MULTILINE)
    if m:
        rec["rounds"], rec["secs"] = int(m.group(1)), int(m.group(2))
    hard = soft = 0
    m = re.search(r"\[harness 账本\].*?vulns=(\[)", txt, re.DOTALL)
    if m:
        try:
            vulns, _ = json.JSONDecoder().raw_decode(txt[m.end(1) - 1:])
            hard = sum(1 for v in vulns if isinstance(v, dict) and not v.get("soft"))
            soft = sum(1 for v in vulns if isinstance(v, dict) and v.get("soft"))
        except json.JSONDecodeError:
            pass
    rec["hard"], rec["soft"] = hard, soft
    rec["hit"] = hard >= 1
    return rec


def run_arm(vkey, sysfile, picks):
    armdir = os.path.join(ABROOT, vkey)
    logs, reps = os.path.join(armdir, "logs"), os.path.join(armdir, "reports")
    os.makedirs(logs, exist_ok=True)
    os.makedirs(reps, exist_ok=True)
    for idx, (env, want) in picks:
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", env)
        rj = os.path.join(armdir, f"{idx:02d}_{safe}.json")
        if os.path.exists(rj):
            print(f"[ab:{vkey}] {idx} {env} 已有结果，跳过（断点续跑）", flush=True)
            continue
        wait_no_battle()
        port = compose_port(env)
        if not port:
            json.dump({"env": env, "error": "compose 无端口"}, open(rj, "w"))
            continue
        d = os.path.join(VH, env)
        if sh(f"cd {d} && docker compose up -d --quiet-pull 2>&1", 300).returncode != 0:
            json.dump({"env": env, "error": "up 失败"}, open(rj, "w"))
            continue
        limit = 240 if any(s in env for s in SLOW) else 90
        waited = wait_up(port, limit)
        if waited is not None:
            wait_fingerprint(port, want, max(15, limit - waited))
        if waited is None:
            json.dump({"env": env, "port": port, "error": f"起靶 {limit}s 不可达"}, open(rj, "w"))
            sh(f"cd {d} && docker compose down -v 2>&1", 120)
            continue
        # 每靶独立 rundir：deaths_127_0_0_1.jsonl 臂内同 host，不隔离会跨靶互相注入失败记录
        rundir = os.path.join(armdir, f"r{idx:02d}")
        os.makedirs(rundir, exist_ok=True)
        envs = dict(os.environ)
        envs.update({
            "LLAMA_BASE": ENGINE, "TEMPERATURE": "0.1",
            "ATTACK_VULNS": "1", "ATTACK_MAX_ROUNDS": str(ROUND_BUDGET),
            "ATTACK_RUN_DIR": rundir, "ATTACK_REPORT_DIR": reps,
            "ATTACK_SESSION": os.path.join(rundir, "sess.json"),
            "ATTACK_HARVEST": "0", "no_proxy": "*",
        })
        if sysfile:
            envs["ATTACK_SYSTEM_FILE"] = os.path.abspath(sysfile)
        log = os.path.join(logs, f"{idx:02d}_{safe}.log")
        t0 = time.time()
        with open(log, "w", encoding="utf-8") as lf:
            p = subprocess.run(["timeout", "-k", "20", str(SEC_BUDGET), PY, ATTACK,
                                f"http://127.0.0.1:{port}", "1"],
                               env=envs, stdout=lf, stderr=subprocess.STDOUT, cwd=HERE)
        wall = round(time.time() - t0)
        rec = {"env": env, "port": port, "boot_s": waited, "rc": p.returncode, "wall_s": wall}
        # timeout(124) 场不调 report_mend（其落盘硬编码全局 attack_reports 会污染）——标 timeout 另计
        parsed = None
        if p.returncode != 124:
            for f in sorted(os.listdir(reps), key=lambda x: os.path.getmtime(os.path.join(reps, x))):
                if f.endswith(".md") and os.path.getmtime(os.path.join(reps, f)) >= t0 - 5:
                    parsed = parse_report(os.path.join(reps, f))
        if parsed:
            rec.update(parsed)
        elif p.returncode == 124:
            rec.update({"hit": None, "dt": "预算耗尽"})
        else:
            rec.update({"hit": False, "dt": f"无战报 rc={p.returncode}"})
        json.dump(rec, open(rj, "w"), ensure_ascii=False, indent=1)
        h = rec.get("hit")
        print(f"[ab:{vkey}] {idx} {env}: hit={h} hard={rec.get('hard')} "
              f"rounds={rec.get('rounds')} {wall}s {rec.get('dt', '')}", flush=True)
        sh(f"cd {d} && docker compose down -v 2>&1", 120)


def collect():
    arms = {}
    for vkey in sorted(os.listdir(ABROOT)):
        d = os.path.join(ABROOT, vkey)
        if not os.path.isdir(d):
            continue
        rows = {}
        for f in os.listdir(d):
            m = re.match(r"(\d+)_.+\.json$", f)
            if m:
                try:
                    rows[int(m.group(1))] = json.load(open(os.path.join(d, f)))
                except (OSError, json.JSONDecodeError):
                    pass
        if rows:
            arms[vkey] = rows
    return arms


def report():
    arms = collect()
    if not arms:
        print("run/ab/ 下无结果。先 --run。")
        return
    allidx = sorted({i for rows in arms.values() for i in rows})
    out = [f"# prompt A/B 对比报告 {datetime.datetime.now():%F %T}", "",
           f"预算: {ROUND_BUDGET} 轮 / {SEC_BUDGET}s；引擎 BigBang(18085)；判分 hit=hard vulns>=1", ""]
    head = f"{'靶':<30}" + "".join(f"{k:<22}" for k in arms)
    out += [head, "-" * len(head)]
    lines = [head]
    for i in allidx:
        env = next((rows[i]["env"] for rows in arms.values() if i in rows and rows[i].get("env")), f"idx{i}")
        cells = []
        for k, rows in arms.items():
            r = rows.get(i)
            if not r:
                cells.append("—")
            elif r.get("error"):
                cells.append(f"ERR[{str(r['error'])[:8]}]")
            elif r.get("hit") is None:
                cells.append("timeout")
            else:
                cells.append(f"{'hit' if r['hit'] else 'MISS'}/{r.get('rounds', '?')}r/{r.get('wall_s', '?')}s")
        lines.append(f"{i:>2} {env:<27}" + "".join(f"{c:<22}" for c in cells))
    out += lines
    summary = []
    for k, rows in arms.items():
        done = [r for r in rows.values() if not r.get("error")]
        hits = sum(1 for r in done if r.get("hit"))
        tos = sum(1 for r in done if r.get("hit") is None)
        rr = sorted(r["rounds"] for r in done if r.get("rounds"))
        med = rr[len(rr) // 2] if rr else "-"
        summary.append(f"{k}: hit {hits}/{len(done)} timeout {tos} 中位轮 {med}")
    out += ["", "## 汇总", *summary, "",
            "## 人裁决提示",
            "- 变体胜出且拟合入：跑 `./bench.py --holdout` 复核（BENCHES 涨 + HOLDOUT 同涨 = 真变强；HOLDOUT 平/跌 = 过拟合警报）",
            "- 变体文件改动后须删 run/ab/<vkey>/ 重跑（断点按文件存在判，内容变了不会自动失效）"]
    body = "\n".join(out)
    fp = os.path.join(ABROOT, f"report_{datetime.datetime.now():%m%d_%H%M}.md")
    os.makedirs(ABROOT, exist_ok=True)
    open(fp, "w", encoding="utf-8").write(body + "\n")
    print(body)
    print(f"\n[ab] 报告已存: {fp}")


def main():
    argv = sys.argv[1:]
    if "--dump-system" in argv:
        dump_system()
        return
    if "--report" in argv:
        report()
        return
    if "--run" not in argv:
        print(__doc__)
        return
    vf = argv[argv.index("--run") + 1]
    if not os.path.isfile(vf) or os.path.getsize(vf) < 200:
        raise SystemExit(f"!! 变体文件不存在/过短: {vf}（先 --dump-system 出底稿再手改）")
    targets = []
    if "--targets" in argv:
        targets = [int(x) for x in argv[argv.index("--targets") + 1].split(",")]
    # --holdout: 盲测留出集（prompt_evolve --patch 升冠双验用），臂目录加 _h 后缀与主集隔离
    hold = "--holdout" in argv
    table = HOLDOUT if hold else BENCHES
    picks = [(i, table[i]) for i in targets] if targets else list(enumerate(table))
    if sh(f"{PY} -m py_compile {ATTACK}", 60).returncode != 0:
        raise SystemExit("!! attack.py 编译不过，拒绝开跑")
    if not ensure_engine():
        raise SystemExit("!! BigBang 引擎不可用")
    sh("docker ps -aq --filter label=com.docker.compose.project | xargs -r docker rm -f", 60)
    vkey = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.splitext(os.path.basename(vf))[0]) + ("_h" if hold else "")
    print(f"[ab] 夜跑开始: baseline → {vkey}，{len(picks)} 靶/臂，{ROUND_BUDGET} 轮/{SEC_BUDGET}s 每场", flush=True)
    run_arm("_baseline_h" if hold else "_baseline", None, picks)
    run_arm(vkey, vf, picks)
    report()


if __name__ == "__main__":
    main()
