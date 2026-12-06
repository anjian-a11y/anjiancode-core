#!/usr/bin/env python3
"""bonsai 后台任务 daemon + 验收闸（档2+3）。
用法（经 ~/bin/llm 或直接 python3 本文件）：
  llm task add "任务描述" [-a "验收命令"] [-w 工作目录]   入队
  llm task list                                            队列状态（…待 ▶跑 ✓过 ✗需人工）
  llm task log <id>                                        看任务日志尾
  llm task rm <id>                                         删任务
  llm taskd                                                起 daemon（单例锁）
状态机：pending → running → pass | needhuman
  - pass：终答 + 验收命令 rc=0（无验收命令标 pass/未验证）
  - needhuman：agent 未达终答（循环/步上限）或验收 3 轮仍败
验收闸：失败回灌最小修复提示，禁推翻重来；交付质量由对拍保证，不由思考保证。
会话隔离：任务史存 run/task_<id>/hist.json（monkey-patch save_sess），不碰用户 TTY last.json。
8G 单 slot：daemon 跑任务时 TTY agent 请求会排队变慢，属预期。"""
import argparse, atexit, contextlib, json, os, signal, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bonsai_agent as ba

RUN = os.path.expanduser("~/lrn/ai/run")
TASKS = os.path.join(RUN, "tasks.jsonl")
LOCK = os.path.join(RUN, "taskd.pid")
MAX_VERIFY = 3

# ---- 会话隔离：ba.agent_loop 全程调 ba.save_sess，patch 成写任务目录 ----
_sess_path = {"p": None}

def _save_sess(hist, cwd):
    if _sess_path["p"]:
        with open(_sess_path["p"], "w", encoding="utf-8") as f:
            json.dump({"ts": time.strftime("%F %T"), "cwd": cwd, "hist": hist},
                      f, ensure_ascii=False)

ba.save_sess = _save_sess

def notify(title, body):
    try:
        subprocess.run(["notify-send", "-a", "bonsai-taskd", title, body],
                       timeout=5, capture_output=True)
    except Exception:
        pass

def load_tasks():
    if not os.path.exists(TASKS):
        return []
    with open(TASKS, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]

def save_tasks(ts):
    tmp = TASKS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for t in ts:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    os.replace(tmp, TASKS)

# ---------------- CLI ----------------
def cli():
    ap = argparse.ArgumentParser(prog="llm task")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("desc")
    a.add_argument("-a", "--accept", default="", help="验收命令（rc=0 为过）")
    a.add_argument("-w", "--cwd", default="", help="工作目录（默认任务沙盒目录）")
    sub.add_parser("list")
    lg = sub.add_parser("log")
    lg.add_argument("id", type=int)
    r = sub.add_parser("rm")
    r.add_argument("id", type=int)
    x = ap.parse_args()
    ts = load_tasks()
    if x.cmd == "add":
        t = {"id": max((y["id"] for y in ts), default=0) + 1,
             "ts": time.strftime("%F %T"), "desc": x.desc, "accept": x.accept,
             "cwd": x.cwd, "status": "pending", "result": ""}
        ts.append(t)
        save_tasks(ts)
        print(f"[task {t['id']}] 已入队：{x.desc[:70]}")
        print(f"  验收：{x.accept}" if x.accept else "  （无验收命令，完成即 pass/未验证）")
    elif x.cmd == "list":
        if not ts:
            print("队列为空")
            return
        for t in ts:
            mark = {"pending": "…", "running": "▶", "pass": "✓", "needhuman": "✗"}.get(t["status"], "?")
            print(f"[{t['id']:>3}] {mark} {t['status']:<10} {t['ts']}  {t['desc'][:48]}")
            if t["result"]:
                print(f"      {t['result'][:100]}")
    elif x.cmd == "log":
        path = os.path.join(RUN, f"task_{x.id}", "task.log")
        if not os.path.exists(path):
            sys.exit(f"[task {x.id}] 无日志")
        sys.stdout.write(open(path, encoding="utf-8", errors="replace").read()[-8000:])
    elif x.cmd == "rm":
        ts2 = [t for t in ts if t["id"] != x.id]
        if len(ts2) == len(ts):
            sys.exit(f"[task {x.id}] 不存在")
        save_tasks(ts2)
        print(f"[task {x.id}] 已删")

# ---------------- daemon ----------------
def run_verify(cmd, cwd):
    p = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=900)
    return p.returncode, (p.stdout + "\n" + p.stderr)[-3000:]

def run_task(t):
    """返回 (status, result)。agent 输出全部重定向进任务日志留痕。"""
    tdir = os.path.join(RUN, f"task_{t['id']}")
    os.makedirs(tdir, exist_ok=True)
    cwd = t["cwd"] or tdir
    os.makedirs(cwd, exist_ok=True)
    _sess_path["p"] = os.path.join(tdir, "hist.json")
    with open(os.path.join(tdir, "task.log"), "a", encoding="utf-8") as logf, \
            contextlib.redirect_stdout(logf):
        print(f"\n===== {time.strftime('%F %T')} task {t['id']} start =====")
        hist = [{"role": "system", "content": ba.SYS},
                {"role": "user", "content": t["desc"]}]
        for attempt in range(1, MAX_VERIFY + 1):
            hist = ba.agent_loop(hist, cwd, 180)
            if hist[-1]["role"] != "assistant":
                return "needhuman", "agent 未达终答（循环/步上限），llm task log 接手"
            if not t["accept"]:
                return "pass", "完成（无验收命令，未验证）"
            rc, out = run_verify(t["accept"], cwd)
            if rc == 0:
                return "pass", f"验收通过（{attempt} 轮）：{out[-200:].strip()}"
            print(f"[验收] 第 {attempt}/{MAX_VERIFY} 轮失败 rc={rc}，回灌最小修复")
            hist.append({"role": "user", "content":
                         f"[验收闸] 验收命令执行失败（rc={rc}），输出尾部：\n{out}\n"
                         "定位失败原因并修复使验收通过。禁止推翻重来——先读失败输出，最小改动修复。"})
        return "needhuman", f"验收 {MAX_VERIFY} 轮未过（最后 rc={rc}），llm task log 查看"

def daemon():
    if os.path.exists(LOCK):
        try:
            pid = int(open(LOCK).read().strip())
            os.kill(pid, 0)
            sys.exit(f"[taskd] 已在跑 pid={pid}，不重复起")
        except (ProcessLookupError, ValueError):
            pass  # 陈锁，接管
    with open(LOCK, "w") as f:
        f.write(str(os.getpid()))
    atexit.register(lambda: os.path.exists(LOCK) and os.remove(LOCK))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
    ba.ensure_engine()
    print(f"[taskd] pid={os.getpid()} 就绪，轮询 {TASKS}（10s）")
    while True:
        ts = load_tasks()
        t = next((x for x in ts if x["status"] == "pending"), None)
        if not t:
            time.sleep(10)
            continue
        t["status"] = "running"
        save_tasks(ts)
        print(f"[taskd] 开跑 [{t['id']}] {t['desc'][:60]}")
        try:
            status, result = run_task(t)
        except Exception as e:
            status, result = "needhuman", f"daemon 异常：{e!r}"
        ts = load_tasks()  # 重载：跑任务期间可能有 add/rm
        for x in ts:
            if x["id"] == t["id"]:
                x["status"], x["result"] = status, result[:400]
        save_tasks(ts)
        notify({"pass": "任务通过", "needhuman": "任务需人工"}.get(status, status),
               f"[{t['id']}] {t['desc'][:60]}")
        print(f"[taskd] [{t['id']}] → {status}")

if __name__ == "__main__":
    cli() if len(sys.argv) > 1 else daemon()
