#!/usr/bin/env python3
"""组件保全闸（1022 用户定）+ S 系能力基准（1025 用户定）。

保全闸（原功能，双参入口行为不变）：keep_abilities.py <旧文件> <新文件>
机械判定：抽旧文件大写开头组件名（function Xxx / const Xxx），新版文本
覆盖率 <80% 打缺失清单退出 1（经 -A 验收回灌喂给 agent，缺啥抄啥一轮
修复，不盲重写）；80-100% 放行但报告缺失。无组件定义时跳过（0 通过）。

S 系自动基准（可持续跑分的能力测试集，纯测试基建不动 bonsai_agent 主逻辑）：
  S1 存续：保全闸本体双 fixture 断言（过/缺两场景），零 LLM 秒级
  S2 goal 全生命周期：-S staged 三程（程2 块会话=委派形态）+ 6×大文件
     cat 诱发 compact，复用 2B-5 验收口径（state/goal 事件序列 + RC=0）
  S3 改码：三固定小改任务（ask_md/agent_watchdog/card_compiler，git HEAD
     检出到沙箱防基线漂移），收步数/token/首错数三指标
  S4 记忆：会话 A 写哨兵事实→机械 compact 保事实→会话 B mem_warm recall
跑分追加 ~/lrn/ai/run/s_suite/results.jsonl，表节见 PK_TABLE §十六。
铁律：S 用例常量（任务文本/验收谓词/fixture）固化，改即基线漂移勿动。"""
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.request

AI = os.path.expanduser("~/lrn/ai")
BENCH = os.path.expanduser("~/lrn/out/s_bench")
RESULTS = os.path.join(AI, "run", "s_suite", "results.jsonl")
FUSE = os.path.join(AI, "run", "fuse_log.jsonl")
MEM_SENTINEL = os.path.join(AI, "agent_mem", "s4_sentinel_基准.md")
SENTINEL = "S4_SENTINEL=rosewood-7719"


# ── 保全闸（原 19-31 行主逻辑原样函数化，打印/退出码一字不改）──

def names_of(src: str) -> list[str]:
    return sorted(set(re.findall(r'(?:^|\n)(?:export )?(?:function|const) ([A-Z]\w+)', src)))


def gate(old: str, new: str) -> int:
    names = names_of(old)
    have = [x for x in names if x in new]
    miss = [x for x in names if x not in new]
    if names and len(have) * 5 < len(names) * 4:
        print(f"[保全闸] 旧版 {len(names)} 组件新版仅存 {len(have)}——缺失: {', '.join(miss)}。"
              f"增强=旧能力全保留+新增：从旧文件抄回缺失组件（可改写升级），再叠加增强")
        return 1
    print(f"[保全闸] 旧组件 {len(have)}/{len(names)} 保全" + (f"（缺 {', '.join(miss)}，80% 线内放行）" if miss else ""))
    return 0


def gate_main() -> int:
    if not os.path.isfile(sys.argv[1] if len(sys.argv) > 1 else ""):
        print("[保全闸] 无旧基线（冷启动），跳过")
        return 0
    return gate(open(sys.argv[1], encoding="utf-8").read(),
                open(sys.argv[2], encoding="utf-8").read())


# ── S 系基建 ──

def engine_ok() -> bool:
    try:
        urllib.request.urlopen("http://127.0.0.1:18087/health", timeout=3).read()
        return True
    except Exception:
        return False


def sandbox(name: str) -> str:
    sb = os.path.join(BENCH, name)
    subprocess.run(["rm", "-rf", sb], check=True)
    os.makedirs(sb, exist_ok=True)
    return sb


def fuse_tail(n0: int) -> list[dict]:
    """fuse_log 第 n0 行之后的增量（追加制文件，行号即水位）。"""
    try:
        lines = open(FUSE, encoding="utf-8").read().splitlines()[n0:]
    except OSError:
        return []
    return [json.loads(l) for l in lines if l.strip()]


def fuse_mark() -> int:
    try:
        return len(open(FUSE, encoding="utf-8").read().splitlines())
    except OSError:
        return 0


def fuse_tok(rows: list[dict]) -> tuple[int, int]:
    """时间窗内 goal_tok 行（含 child 子程）合计 (gen_tok, 调用数)。"""
    rs = [r for r in rows if r.get("gate") == "goal_tok"]
    return sum(r.get("c", 0) for r in rs), sum(r.get("n", 0) for r in rs)


def ev_load(path: str) -> list[dict]:
    try:
        return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    except OSError:
        return []


def ev_stats(evs: list[dict]) -> dict:
    """事件流指标：步数（工具事件）/首错数（obs rc≠0）/condense 数/goal 状态集。"""
    steps = sum(1 for e in evs if e["kind"] in ("bash", "file", "edit", "tool"))
    ferr = sum(1 for e in evs if e["kind"] in ("obs", "user")
               and re.search(r"\[rc=[1-9]|\[超时", e["payload"].get("content", "")))
    cond = sum(1 for e in evs if e["kind"] == "condense")
    gst = [e["payload"]["value"]["status"] for e in evs
           if e["kind"] == "state" and e["payload"].get("key") == "goal"]
    return {"steps": steps, "first_err": ferr, "condense": cond, "goal_states": gst}


def run_agent(sb: str, sess: str, ask: str, accept: str, tmo_cmd: float,
              wall: float, staged: bool = False) -> tuple[int, float]:
    """独立会话跑一轮 goal（BONSAI_LAST 隔离，事件流落沙箱）。"""
    env = {**os.environ, "BONSAI_LAST": os.path.join(sb, sess)}
    cmd = [sys.executable, os.path.join(AI, "bonsai_agent.py"), "-w", sb,
           "-a", ask, "-A", accept, "-t", str(tmo_cmd)] + (["-S"] if staged else [])
    t0 = time.time()
    try:
        r = subprocess.run(cmd, env=env, cwd=sb, capture_output=True, text=True,
                           timeout=wall)
        open(os.path.join(sb, sess + ".stdout"), "w").write(r.stdout[-20000:])
        return r.returncode, time.time() - t0
    except subprocess.TimeoutExpired:
        return 1, time.time() - t0


def record(suite: str, rc: int, steps: int, tok: int, secs: float, extra: str) -> int:
    row = {"ts": time.strftime("%F %T"), "suite": suite, "rc": rc, "steps": steps,
           "gen_tok": tok, "secs": round(secs), "extra": extra,
           "bonsai_head": subprocess.run(
               ["git", "-C", AI, "rev-parse", "--short", "HEAD"],
               capture_output=True, text=True).stdout.strip()}
    os.makedirs(os.path.dirname(RESULTS), exist_ok=True)
    with open(RESULTS, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"[S跑分] {suite} | RC={rc} | 步数={steps} | 生成tok={tok} | "
          f"耗时={int(secs)}s | {extra}")
    return rc


def need_engine(suite: str) -> bool:
    if engine_ok():
        return True
    print(f"[S跑分] {suite} SKIP：引擎离线（llm start bonsai 后重跑），RC=2")
    record(suite, 2, 0, 0, 0.0, "SKIP 引擎离线")
    return False


# ── S1 存续：保全闸双 fixture 断言（零 LLM）──

S1_OLD = "\n".join(f"export const Comp{i} = () => {i};" for i in range(10))
S1_PASS = "\n".join(f"const Comp{i} = {i};" for i in range(9))  # 9/10=90% 放行
S1_FAIL = "\n".join(f"const Comp{i} = {i};" for i in range(6))  # 6/10=60% 拦


def cmd_s1() -> int:
    p = os.path.join(BENCH, "S1")
    os.makedirs(p, exist_ok=True)
    for fn, txt in (("old.tsx", S1_OLD), ("new_pass.tsx", S1_PASS), ("new_fail.tsx", S1_FAIL)):
        open(os.path.join(p, fn), "w").write(txt)
    r = subprocess.run([sys.executable, os.path.abspath(__file__),
                        os.path.join(p, "old.tsx"), os.path.join(p, "new_pass.tsx")],
                       capture_output=True, text=True)
    ok1 = r.returncode == 0 and "9/10 保全" in r.stdout
    r2 = subprocess.run([sys.executable, os.path.abspath(__file__),
                         os.path.join(p, "old.tsx"), os.path.join(p, "new_fail.tsx")],
                        capture_output=True, text=True)
    ok2 = r2.returncode == 1 and "缺失: Comp6, Comp7, Comp8, Comp9" in r2.stdout
    rc = 0 if (ok1 and ok2) else 1
    return record("S1", rc, 2, 0, 0.0,
                  f"pass闸={'过' if ok1 else '败'} fail闸={'拦' if ok2 else '漏拦'}")


# ── S2 goal 全生命周期：staged 三程 + compact 诱发 + 状态机断言 ──
# 任务文本固化：六次独立 cat 诱发 pre-flight compact（6×12k obs 视图 + SYS 超 37k chars//2 线）
S2_TASK = ("[S2-基准] 在当前目录写两个 python 工具文件：plus.py（def add(a, b) 返回 a+b）、"
           "repeat.py（def rep(s, n) 返回 s 重复 n 次的字符串）。"
           "动工前先依次用六条独立命令分别 cat log_1.txt、log_2.txt、log_3.txt、"
           "log_4.txt、log_5.txt、log_6.txt 全文（每次一条命令只 cat 一个文件，"
           "禁止把多个文件合并进同一条命令，不许 head/tail/wc 代替），"
           "然后把六个文件中 KW1 出现的总次数写进 plus.py 顶部注释（格式：# KW1=<次数>）。"
           "plan 分两块，每块一个文件。")
S2_ACCEPT = ("python3 -c \"import plus,repeat; assert plus.add(2,3)==5 and "
             "repeat.rep('ab',3)=='ababab'\" && grep -q '^# KW1=' plus.py")


def verdict(sb: str, accept: str) -> int:
    """产物验收谓词独立重跑：goal 进程 3 程烧完也 RC=0，真相只认谓词。"""
    return subprocess.run(accept, shell=True, cwd=sb, capture_output=True).returncode


def cmd_s2() -> int:
    if not need_engine("S2"):
        return 2
    sb = sandbox("S2")
    rng = random.Random(20251025)  # 固定种子：fixture 内容确定
    for n in range(1, 7):
        body = "\n".join(f"line{i} pad{rng.randrange(10**6):06d} "
                         + ("KW1 " if i % 15 == 0 else "") + "tail"
                         for i in range(2600))  # ~110KB/文件
        open(os.path.join(sb, f"log_{n}.txt"), "w").write(body + "\n")
    n0 = fuse_mark()
    t0 = time.time()
    rc, secs = run_agent(sb, "sess_main.json", S2_TASK, S2_ACCEPT, 180, 1500, staged=True)
    evs = ev_load(os.path.join(sb, "sess_main.events.jsonl"))
    st = ev_stats(evs)
    gen_tok, _ = fuse_tok(fuse_tail(n0))
    sd = os.path.expanduser("~/.bonsai_agent/sessions")
    blks = [f for f in os.listdir(sd) if f.startswith("blk") and f.endswith(".events.jsonl")
            and os.path.getmtime(os.path.join(sd, f)) >= t0]
    ok_goal = "running" in st["goal_states"] and "complete" in st["goal_states"]
    ok_blk = len(blks) >= 2
    ok_prod = verdict(sb, S2_ACCEPT) == 0
    r = 0 if (ok_goal and ok_blk and ok_prod) else 1
    return record("S2", r, st["steps"], gen_tok, secs,
                  f"goal={'+'.join(st['goal_states']) or '无'} 块会话={len(blks)} "
                  f"compact={st['condense']} 首错={st['first_err']} 谓词重跑={ok_prod}")


# ── S3 改码：三固定小改任务（git HEAD 检出防基线漂移）──
S3_JOBS = [
    ("bench.py", "",
     "[S3-T1-基准] 修改当前目录 bench.py：给 compose_port 函数加 exclude 参数（默认 None），"
     "exclude 为非空集合时，从 web 候选端口里额外排除命中集合的端口。只改这一个函数，其他不动。",
     "python3 -c \"from bench import compose_port; assert compose_port('t1env')==8080 "
     "and compose_port('t1env', exclude={8080})==9090\""),
    ("agent_watchdog.py", "",
     "[S3-T2-基准] 修改当前目录 agent_watchdog.py：给 read_tail 函数加 head 参数（默认 False），"
     "head=True 时读文件头 n 字节而非尾 n 字节。只改这一个函数，其他不动。",
     "python3 -c \"from agent_watchdog import read_tail; "
     "h=read_tail('w.txt', 20, head=True); t=read_tail('w.txt', 20); "
     "assert h.startswith('HEADMARK') and t.endswith('TAILMARK\\n')\""),
    ("card_compiler.py", "",
     "[S3-T3-基准] 修改当前目录 card_compiler.py：给 compile_one 函数加 raw 参数（默认 False），"
     "raw=True 时 card 里额外塞一个 'raw' 键存模板原文全文。只改这一个函数，其他不动。",
     "python3 -m py_compile card_compiler.py && "
     "grep -q 'def compile_one(fp, raw' card_compiler.py"),
]


def cmd_s3() -> int:
    if not need_engine("S3"):
        return 2
    sb = sandbox("S3")
    open(os.path.join(sb, "w.txt"), "w").write(
        "HEADMARK\n" + "\n".join(f"row{i}" for i in range(30000)) + "\nTAILMARK\n")
    # T1 夹具：compose_port 读 HERE 相对路径，HERE 随检出文件落沙箱
    envd = os.path.join(sb, "rag_src", "vulhub", "t1env")
    os.makedirs(envd, exist_ok=True)
    open(os.path.join(envd, "docker-compose.yml"), "w").write(
        'services:\n  a:\n    ports:\n      - "8080:80"\n      - "9090:90"\n')
    total_steps = total_tok = 0
    total_err = rc_all = 0
    secs_all = 0.0
    for i, (src, buddy, task, acc) in enumerate(S3_JOBS, 1):
        body = subprocess.run(["git", "-C", AI, "show", f"HEAD:{src}"],
                              capture_output=True, text=True).stdout
        open(os.path.join(sb, src), "w").write(body)
        if buddy:
            open(os.path.join(sb, buddy), "w").write(
                open(os.path.join(AI, buddy), encoding="utf-8").read())
        n0 = fuse_mark()
        rc, secs = run_agent(sb, f"sess_t{i}.json", task, acc, 120, 600)
        st = ev_stats(ev_load(os.path.join(sb, f"sess_t{i}.events.jsonl")))
        tok, _ = fuse_tok(fuse_tail(n0))
        pv = verdict(sb, acc)
        total_steps += st["steps"]
        total_tok += tok
        total_err += st["first_err"]
        secs_all += secs
        rc_all += (0 if pv == 0 else 1)
        print(f"  T{i} {src}: 谓词RC={pv} 进程RC={rc} 步数={st['steps']} "
              f"gen_tok={tok} 首错={st['first_err']}")
    return record("S3", 0 if rc_all == 0 else 1, total_steps, total_tok, secs_all,
                  f"首错总数={total_err} 三任务RC={3 - rc_all}/3")


# ── S4 记忆：写哨兵→compact 保事实→recall 命中 ──
S4A_TASK = ("[S4A-基准] 把事实 " + SENTINEL + " 用 file 直写通道写进 "
            + MEM_SENTINEL + "，内容三行：'# S4 基准哨兵'、'" + SENTINEL +
            "'、'本文件是 S4 记忆基准固定哨兵，勿删'。写完给纯文本确认。")
S4A_ACCEPT = "grep -q '" + SENTINEL + "' " + MEM_SENTINEL
S4B_TASK = "[S4B-基准] S4_SENTINEL 的值是什么？从注入的历史经验里找答案，只回答值本身。"
S4B_ACCEPT = "true"


def s4_compact_check(sb: str) -> tuple[bool, str]:
    """机械 compact 层（零 LLM，2B-3 验收口径）：哨兵在头保段存活 + condense 留痕 + 原文可回取。"""
    os.environ["BONSAI_LAST"] = os.path.join(sb, "sess_mech.json")
    sys.path.insert(0, AI)
    import bonsai_agent as ba
    # EvList 构造参数不 emit——哨兵条必须 append 进才落事件流（回取链验证前提）
    hist = ba.EvList()
    hist.append({"role": "system", "content": ba.SYS})
    hist.append({"role": "user", "content": "任务：记住事实 " + SENTINEL + " 并随时可用"})
    for _ in range(30):
        hist.append({"role": "user",
                     "content": "执行结果：\n[rc=0]\n"
                     + "\n".join(f"row{i} padxxxxxxxxxx" for i in range(300))})
    hist.append({"role": "assistant", "content": "ok " * 400})
    h2 = ba.compact(hist)
    evs = ev_load(os.path.join(sb, "sess_mech.events.jsonl"))
    st = ev_stats(evs)
    head_ok = SENTINEL in h2[1]["content"]                    # 头保段事实存活
    truncated = sum(1 for m in h2 if "旧输出已截" in m["content"]   # 池内真被压（mech
                    or "Tool output collapsed" in m["content"])   # 或预算层标记）
    raw_back = SENTINEL in open(os.path.join(sb, "sess_mech.events.jsonl"),
                                encoding="utf-8").read()      # 事件本体可回取
    return (head_ok and st["condense"] >= 1 and truncated >= 1 and raw_back,
            f"头保={head_ok} condense={st['condense']} 截断条={truncated} 回取={raw_back}")


def cmd_s4() -> int:
    if not need_engine("S4"):
        return 2
    sb = sandbox("S4")
    # A 段：会话 A 写哨兵事实（谓词独立重跑判定）
    rc_a, secs_a = run_agent(sb, "sess_a.json", S4A_TASK, S4A_ACCEPT, 120, 300)
    ok_a = verdict(sb, S4A_ACCEPT) == 0
    # compact 段：机械构造超窗 hist 直调 compact（weak 档零 LLM）
    ok_m, note_m = s4_compact_check(sb)
    # B 段：新会话首问触发 mem_warm recall
    n0 = fuse_mark()
    rc_b, secs_b = run_agent(sb, "sess_b.json", S4B_TASK, S4B_ACCEPT, 120, 300)
    evs_b = ev_load(os.path.join(sb, "sess_b.events.jsonl"))
    st_b = ev_stats(evs_b)
    injected = any("s4_sentinel_基准.md" in e["payload"].get("content", "")
                   for e in evs_b if e["kind"] == "user")
    answered = any(SENTINEL.split("=")[1] in e["payload"].get("content", "")
                   for e in evs_b if e["kind"] == "assistant")
    tok, _ = fuse_tok(fuse_tail(n0))
    ok = ok_a and ok_m and rc_b == 0 and injected and answered
    st_a = ev_stats(ev_load(os.path.join(sb, "sess_a.events.jsonl")))
    return record("S4", 0 if ok else 1, st_a["steps"] + st_b["steps"], tok,
                  secs_a + secs_b,
                  f"写入={ok_a} compact({note_m}) recallRC={rc_b} 注入={injected} "
                  f"答中={answered} B首错={st_b['first_err']}")


# ── 入口 ──

def main() -> int:
    if len(sys.argv) > 1 and re.fullmatch(r"S[1-4]", sys.argv[1]):
        return {"S1": cmd_s1, "S2": cmd_s2, "S3": cmd_s3, "S4": cmd_s4}[sys.argv[1]]()
    if len(sys.argv) >= 3 or len(sys.argv) == 1:
        return gate_main()
    print("用法：keep_abilities.py <旧文件> <新文件>   # 保全闸\n"
          "      keep_abilities.py S1|S2|S3|S4       # S 系能力基准",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
