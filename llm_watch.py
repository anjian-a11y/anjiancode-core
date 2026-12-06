#!/usr/bin/env python3
"""llm watch：bonsai agent 运行面板（1021 用户提）——进度/ctx 水位/切块池/块级
ctx 与状态/关键事件流。零侵入：只读运行进程 stdout 日志（/proc/PID/fd/1）+
task_plan.md 池勾选，不改 agent 一行。用法：llm watch [-i 秒] [-n 编号] [--once]
  -n N=实时跟随 #N 号 agent 流式输出；-i N=面板刷新间隔"""
import codecs
import glob
import os
import re
import subprocess
import sys
import time

CTX_RE = re.compile(r"\[ctx (\d+(?:\.\d+)?)k/(\d+)k")
TAKE_RE = re.compile(r"\[staged2\] 取块：(.+)")
RC_RE = re.compile(r"\[staged2\] 块验收 rc=(\d+)，(机械勾选|未过不勾)")
ANSI_RE = re.compile(r"\033\[[0-9;]*m")
TAG_RE = re.compile(r"^\s*\[[^\]\n]{1,24}\]")   # 行首 [遥测标签] 行不算内容
WRITE_RE = re.compile(r"已(?:写入|追加) (\S+)（本段 (\d+) 字节，累计 (\d+) 字节")
CAP = 37.0
RST, B, GY = "\033[0m", "\033[1m", "\033[90m"


def stream_tail(path, n=5, width=150):
    """流式尾窗（1022 用户提）：日志尾部去 ANSI/遥测行后取最后 n 行内容行。
    think 整轮 end='' 无换行=超长单行，取尾 width 字符即"当前想到哪"。"""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            sz = f.tell()
            f.seek(max(0, sz - 60000))
            lines = f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return []
    for i in range(len(lines) - 1, -1, -1):  # 1022 go 多轮共用日志：只取最后一道轮标记后
        if lines[i].startswith("===== 轮"):
            lines = lines[i + 1:]
            break
    out = []
    for ln in lines:
        ln = ANSI_RE.sub("", ln).rstrip()
        if not ln or ln.startswith("=====") or TAG_RE.match(ln):
            continue
        out.append(ln[-width:])
    return out[-n:]


def discover():
    out = subprocess.run(["pgrep", "-af", "bonsai_agent.py"],
                         capture_output=True, text=True).stdout
    ags = []
    blk_tasks = {}  # 块子程 ask 真任务行（进程跳过时存下，供日志合成条目用）
    for ln in out.splitlines():
        pid = ln.split()[0]
        try:
            cmd = open(f"/proc/{pid}/cmdline", "rb").read().decode().split("\0")
            cwd = os.path.realpath(f"/proc/{pid}/cwd")
            fd1 = os.path.realpath(f"/proc/{pid}/fd/1")
        except OSError:
            continue
        if cmd and cmd[0].endswith("timeout"):  # 壳与本体双捕去重（1022）
            continue
        a = cmd[cmd.index("-a") + 1] if "-a" in cmd else ""
        if "[本块任务]" in a:  # 块子程：ask 前缀是预热/锚定文案，真任务在 [本块任务] 行后
            task = a.split("[本块任务]")[1].split("\n")[1][:56]
        elif a.startswith("[历史经验]"):  # 主会话：剥预热前缀取任务句
            task = a.split(")", 1)[1].lstrip()[:56] or a[:56]
        else:
            task = a[:56]
        mb = re.search(r"staged2_blk(\d+)", fd1)  # 块日志 fd=块身份铁证
        task = f"[块{mb.group(1)}] {task}" if mb else task
        if "[本块任务]" in a and mb is None:
            blk = a.split("[本块任务]")[1].split("\n")[1][:56]
            m2 = re.match(r"块(\d+)", blk)
            if m2:
                blk_tasks[m2.group(1)] = blk
            continue  # 块子程 stdout=PIPE（_relay 转发）无遥测，跳过让日志合成条目顶替（1022）
        et = subprocess.run(["ps", "-o", "etime=", "-p", pid],
                            capture_output=True, text=True).stdout.strip()
        ags.append(dict(pid=pid, task=task, staged="-S" in cmd, cwd=cwd,
                        log=fd1 if os.path.isfile(fd1) else None, et=et))
    # 1022 块子程观测盲区补：stdout=PIPE（_relay 转发）fd 非文件，watch 摸不到——
    # 直接扫块日志活文件合成条目（父程 _relay 持续写=mtime 新鲜即活块）
    root = next((a["cwd"] for a in ags if a["cwd"]), "")
    gs = sorted(glob.glob("/tmp/staged2_blk*.log"), key=os.path.getmtime,
                reverse=True)
    if gs:  # 块日志横幅自带 cwd=（块子程 cwd 铁证，比父进程 cwd 准）
        try:
            m0 = re.search(r"cwd=(\S+?)\x1b", open(gs[0], errors="ignore").readline())
            if m0:
                root = m0.group(1)
        except OSError:
            pass
    now = time.time()
    own = {a["log"] for a in ags if a["log"]}  # 进程条目已持日志不重复合成
    for f in sorted(glob.glob("/tmp/staged2_blk*.log")):
        idle = int(now - os.path.getmtime(f))
        if f not in own and idle < 300:  # 300s 窗：块 think/工具段长静默不误杀（120s 实测太紧）
            n = re.search(r"blk(\d+)", f).group(1)
            ags.append(dict(pid=f"块#{n}", task=blk_tasks.get(n) or f"staged2 块#{n}",
                            staged=True, cwd=root, log=f, et=f"静默{idle}s",
                            phase="staged2 块实现"))
    return ags


def parse(path, staged=True):
    """尾部事件解析：取块行切割块区段，区间内 ctx 归属该块（峰值+当前）。"""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            sz = f.tell()
            f.seek(max(0, sz - 300000))
            lines = f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return [], None
    for i in range(len(lines) - 1, -1, -1):  # 1022 go 多轮共用日志：只解析最后一道轮标记后
        if lines[i].startswith("===== 轮"):
            lines = lines[i:]
            break
    phase = "程1 设计" if staged else "goal 循环"
    write = ""   # 最近写盘（1022：goal 标题整轮静态，进度看这个）
    cur, main_ctx, blocks, events = None, None, [], []
    for ln in lines:
        m = CTX_RE.search(ln)
        if m:
            v = float(m.group(1))
            if cur is not None:
                cur["peak"] = max(cur["peak"], v)
                cur["ctx"] = v
            else:
                main_ctx = v
            continue
        m = TAKE_RE.search(ln)
        if m:
            phase = "staged2 块实现"
            cur = {"name": m.group(1)[:52], "peak": 0.0, "ctx": 0.0,
                   "rc": None, "done": False}
            blocks.append(cur)
            events.append(("取块", m.group(1)[:40]))
            continue
        m = RC_RE.search(ln)
        if m and cur is not None:
            cur["rc"] = m.group(1)
            cur["done"] = "勾选" in m.group(2)
            events.append(("块验收", f"rc={m.group(1)} {m.group(2)}"))
            cur = None
            continue
        m = WRITE_RE.search(ln)
        if m:
            write = f"{m.group(1).split('/')[-1]} 累计{int(m.group(3)) // 1024}k"
        if "检出本任务 plan" in ln:
            phase = "断点重续→staged2"
            events.append(("plan", "检出本任务 plan 重续"))
        elif ln.startswith("[compact]"):
            events.append(("compact", "机械截断旧回显/回复"))
        elif "HTTP 400" in ln:
            events.append(("400", "ctx 顶爆强制压缩重试"))
        elif "零正文轮" in ln:
            phase = "think 烧干→重试"
            events.append(("think", ln.strip()[7:47]))
        elif "程序跑完" in ln:
            phase = ln.strip()[7:24]
            events.append(("goal", ln.strip()[7:60]))
            main_ctx = None          # 程间重置，下一程水位重新计
    dedup = [e for i, e in enumerate(events) if i == 0 or events[i - 1] != e]
    return dedup[-6:], dict(phase=phase, main_ctx=main_ctx, blocks=blocks,
                            write=write)


def pool_status(cwd):
    pf = os.path.join(cwd, "task_plan.md")
    rows = []
    if os.path.exists(pf):
        for ln in open(pf, errors="ignore"):
            m = re.match(r"^- \[( |x)\] (.+)", ln.strip())
            if m:
                rows.append((m.group(1) == "x", m.group(2)[:44]))
    return rows


def bar(v):
    if not v:
        return "░" * 10 + "    --"
    r = int(v / CAP * 10 + 0.5)
    return "▓" * min(r, 10) + "░" * max(10 - r, 0) + f" {v:.1f}k/{CAP:.0f}k"


def col(v):
    return "\033[31m" if v / CAP > .85 else "\033[33m" if v / CAP > .6 else "\033[32m"


def render(ags):
    print("\033[2J\033[H" + B + "=== llm watch · bonsai agent 运行面板 ===" + RST)
    if not ags:
        print(GY + "无运行中 agent 进程" + RST)
        return
    for i, a in enumerate(ags):
        print(f"\n{B}● #{i} PID {a['pid']}{RST} {a['task']}")
        print(GY + f"  {'staged' if a['staged'] else 'goal'} 模式 | "
              f"运行 {a['et']} | {a['cwd']}" + RST)
        ev, st = parse(a["log"], a["staged"]) if a["log"] else ([], None)
        if st is None:
            print(GY + "  TTY 交互（stdout 非文件，无遥测）" + RST)
            continue
        if st["write"]:
            print(f"  ✍ 最近写盘: {st['write']}")
        tail = stream_tail(a["log"])
        print(GY + "  ▶ 流式尾窗：" + RST)
        if not tail:
            print(GY + "  │ （本轮暂无内容行——等波次/纯遥测中）" + RST)
        else:
            for i in range(5):
                print(GY + "  │ " + (tail[i] if i < len(tail) else "") + RST)
        mc = st["main_ctx"]
        print(f"  阶段: {st['phase']}   ctx "
              f"{col(mc) if mc else ''}{bar(mc)}{RST}")
        cur = st["blocks"][-1] if st["blocks"] and st["blocks"][-1]["rc"] is None else None
        if cur:
            print(f"  ▶ 当前块: {cur['name']}\n"
                  f"    块 ctx {col(cur['ctx']) if cur['ctx'] else ''}"
                  f"{bar(cur['ctx'])}{RST} 峰值 {cur['peak']:.1f}k")
        rows = pool_status(a["cwd"]) if a["pid"].isdigit() and a["staged"] else []  # 1023：机械勾选只在 -S 块验收路径，增强轮池必陈旧不刷
        if rows:
            done = sum(r[0] for r in rows)
            print(f"  池 {done}/{len(rows)}：")
            for ck, txt in rows:
                mark = "\033[32m[x]\033[0m" if ck else "\033[90m[ ]\033[0m"
                peak = next((f"{GY}  峰值 {b['peak']:.1f}k{RST}"
                             for b in st["blocks"] if txt[:16] in b["name"]), "")
                print(f"    {mark} {txt}{peak}")
        if ev:
            print(GY + "  尾事件：")
            for k, v in ev:
                print(GY + f"    · {k}: {v}" + RST)


def follow(idx):
    """llm watch -n N：跟随 #N 号 agent 实时流式输出（1023 用户提）。"""
    ags = discover()
    if not (0 <= idx < len(ags)):
        sys.exit(f"无 #{idx} 号 agent（当前 {len(ags)} 个：#0~#{len(ags)-1}）")
    a = ags[idx]
    if not a["log"]:
        sys.exit(f"#{idx}（PID {a['pid']}）stdout 非文件（TTY 交互），无日志可跟")
    print(GY + f"跟随 #{idx} PID {a['pid']} {a['task'][:44]}\n  日志 {a['log']}（Ctrl+C 退出）\n"
          + "─" * 60 + RST)
    dec = codecs.getincrementaldecoder("utf-8")("ignore")  # 跨 chunk 多字节安全
    f = open(a["log"], "rb")
    sz = f.seek(0, 2)
    f.seek(max(0, sz - 2048))          # 接入引子：先回放尾 2k 让用户知道"刚到哪"
    sys.stdout.write(dec.decode(f.read()) + RST + "\n" + "─" * 60 + "\n")
    sys.stdout.flush()
    quiet = 0
    linew = 0   # 当前行已出字符数：think end='' 无换行，超长单行逼终端整行 reflow 卡顿（1023 实证日志写入平滑而显示一串一串），显示层 180 字软换行削掉
    while True:
        chunk = f.read()
        if chunk:
            out = []
            for ch in dec.decode(chunk):
                out.append(ch)
                linew = 0 if ch == "\n" else linew + 1
                if linew == 180:
                    out.append("\n")
                    linew = 0
            sys.stdout.write("".join(out))
            sys.stdout.flush()
            quiet = 0
            continue
        if not os.path.exists(f"/proc/{a['pid']}"):
            sys.exit(GY + "\n[agent 已退出，跟随结束]" + RST)
        time.sleep(0.25)
        quiet += 1
        if quiet % 80 == 0:   # 20s 无新字节打一跳：静默源=prefill（20k ctx ~20s）/bash 执行/深思考，非断流
            print(GY + f"\n[{quiet // 4}s 无新输出 — agent 活着（prefill/工具执行/思考中）]" + RST,
                  flush=True)


def main():
    iv, once, args = 1.0, False, sys.argv[1:]   # 1022 默认 5s→1s（流式观感下限）
    if "--once" in args:
        once = True
        args.remove("--once")
    if "-n" in args:   # 1023 语义换位：-n=agent 编号跟随；间隔让位 -i
        follow(int(args[args.index("-n") + 1]))
        return
    if "-i" in args:
        iv = float(args[args.index("-i") + 1])
    while True:
        render(discover())
        if once:
            break
        time.sleep(iv)


if __name__ == "__main__":
    main()
