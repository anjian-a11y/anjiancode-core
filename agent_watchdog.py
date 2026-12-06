#!/usr/bin/env python3
import os
"""agent 沼泽监测器（只读）：识别"绕圈/超长失控"，L1 告警落盘，永不自动干预（防降低推理深度）。
设计依据（2026-10-06 用户校准）：
  - task 计数/纯推演轮数不作判据——多 task 可能是分模块构思，误伤深度推理
  - 8-gram 重复率 >40% 仅告警：递归式深推演合法，自动掐断会系统性惩罚深度思考
  - 单 task n_gen >24000 告警：token 锚定（不用时长换算，免疫吞吐波动）。
    坐标：合法深推实证 5K-15K < 告警线 24K < COMPACT_AT 34000 < 安全线 40960 < 硬顶 45056
数据源：引擎日志 /tmp/llm_bonsai.log 的 print_timing 行、agent stdout 日志。
用法：python3 agent_watchdog.py <agent_stdout_log> [轮询间隔秒，默认30]
"""
import re, sys, time, collections

ENGINE_LOG = "/tmp/llm_bonsai.log"
ALERT = os.path.expanduser("~/lrn/ai/watchdog_alert.log")
TASK_RE = re.compile(r"task (\d+) \| n_gen =\s*(\d+)")
REPEAT_TH = 0.40        # 8-gram 重复率阈值（仅告警）
NGEN_TH = 24000         # 单 task 生成 token 告警线（35t/s 下 ≈11 分钟，但锚定 token 不锚定时间）

def read_tail(path, n=60000):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2); size = f.tell()
            f.seek(max(0, size - n))
            return f.read().decode("utf-8", "ignore")
    except FileNotFoundError:
        return ""

def engine_tasks():
    """返回 [(task_id, n_gen, 时间戳秒)]，从日志 print_timing 提取"""
    out = []
    for line in read_tail(ENGINE_LOG, 200000).splitlines():
        m = TASK_RE.search(line)
        if m:
            ts = line.split(" I slot")[0]
            try:
                h, mi, s = ts.split(":")
                sec = int(h) * 3600 + int(mi) * 60 + float(s)
                out.append((int(m.group(1)), int(m.group(2)), sec))
            except ValueError:
                pass
    return out

def bash_count(log):
    return read_tail(log).count("执行结果：")

def think_repeat(log):
    """agent stdout 灰字 think 区尾部的 8-gram 重复率"""
    txt = read_tail(log)[-20000:]
    # 只看最近段；按 token 粗切（词级）
    words = txt.split()
    tail = words[-400:] if len(words) > 400 else words
    grams = [" ".join(tail[i:i+8]) for i in range(len(tail) - 8)]
    if len(grams) < 20:
        return 0.0
    c = collections.Counter(grams)
    dup = sum(v - 1 for v in c.values() if v > 1)
    return dup / len(grams)

def alert(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line)
    with open(ALERT, "a") as f:
        f.write(line + "\n")

def main():
    agent_log = sys.argv[1]
    interval = float(sys.argv[2]) if len(sys.argv) > 2 else 30
    prev_alert = 0
    while True:
        tasks = engine_tasks()
        now = time.time()
        if not tasks:
            time.sleep(interval); continue
        # 判据：单 task 生成 token 数（token 锚定）
        by_gen = {}
        for tid, gen, sec in tasks[-2000:]:
            by_gen[tid] = max(by_gen.get(tid, 0), gen)
        if by_gen:
            t, g = max(by_gen.items(), key=lambda x: x[1])
            if g > NGEN_TH and now - prev_alert > 300:
                alert(f"沼泽嫌疑[单task生成超限] task {t} n_gen={g} > {NGEN_TH}（已越合法深推区，逼近 COMPACT_AT 34000）")
                prev_alert = now
        # 判据：think 重复率（仅告警）
        r = think_repeat(agent_log)
        if r > REPEAT_TH and now - prev_alert > 300:
            alert(f"沼泽嫌疑[think绕圈] 8gram重复率 {r:.0%}")
            prev_alert = now
        time.sleep(interval)

if __name__ == "__main__":
    main()
