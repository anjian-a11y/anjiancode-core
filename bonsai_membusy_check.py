#!/usr/bin/env python3
"""校验 mem_busy_percent 指标可信度。

方法：用 torch 做已知带宽的纯流式读（定标 860 GB/s），
同期采样 mem_busy_percent。若 mem_busy 呈正比上升到高位，指标可信；
若始终个位数，说明 RDNA3 上该 sysfs 字段不代表 DRAM 控制器占用。
"""
import torch, time, threading, os

D = "/sys/class/drm/card1/device"
def rd(f):
    try: return int(open(f"{D}/{f}").read().strip())
    except Exception: return -1

def monitor(stop, out):
    g, m = [], []
    while not stop.is_set():
        g.append(rd("gpu_busy_percent")); m.append(rd("mem_busy_percent"))
        time.sleep(0.05)
    out["g"], out["m"] = g, m

def summarize(a, name):
    v = [x for x in a if x >= 0]
    if not v: print(f"{name}: 无数据"); return
    v.sort()
    print(f"  {name:<14} 中位 {v[len(v)//2]:5.0f}%  均值 {sum(v)/len(v):5.1f}%  最大 {max(v)}%  (n={len(v)})")

dev = "cuda"
N = 1024 * 1024 * 1024 // 4      # 1 GiB
x = torch.randn(N, device=dev, dtype=torch.float32)
gb_per = N * 4 / 1e9

for _ in range(3): torch.sum(x)
torch.cuda.synchronize()

for label, load, iters in (("idle", 0, 20), ("full-load", 1, 120)):
    stop = threading.Event(); out = {}
    th = threading.Thread(target=monitor, args=(stop, out)); th.start()
    st, en = torch.cuda.Event(True), torch.cuda.Event(True)
    st.record()
    for i in range(iters):
        if load: torch.sum(x)
        else: time.sleep(0.05)
    en.record(); torch.cuda.synchronize()
    stop.set(); th.join()

    ms = st.elapsed_time(en)
    bw = (gb_per * iters / (ms / 1000)) if load else 0.0
    print(f"\n[{label}] {iters} 次 sum / {ms:.0f} ms  → {bw:.0f} GB/s")
    summarize(out["g"], "GPU 占用")
    summarize(out["m"], "内存控制器占用")
