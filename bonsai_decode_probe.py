#!/usr/bin/env python3
import os
"""Phase 0 核心测量：解码段（decode）的带宽占用率。

设计要点：
- 采样带高精度时间戳，请求的开始/结束也打时间戳，事后按窗口筛样本，
  只统计「纯解码期」的 mem_busy —— 避免 prompt eval 段把均值稀释。
- 同时区分 prompt eval 窗口，两个阶段分开报。
- 输出每 token 的实际 DRAM 流量推算，与「权重 5.94 GB/token」理论值对照。
"""
import json, sys, time, urllib.request, threading, os

D = "/sys/class/drm/card1/device"
PORT = int(os.environ.get("PORT", "18099"))

def rd(f):
    try: return int(open(f"{D}/{f}").read().strip())
    except Exception: return -1

samples = []      # (t, gpu, mem, pwr)
stop = threading.Event()

def monitor():
    while not stop.is_set():
        samples.append((time.time(), rd("gpu_busy_percent"),
                        rd("mem_busy_percent"), rd("hwmon/hwmon0/power1_average")))
        time.sleep(0.02)

PROMPT = ("请详细解释 Transformer 中自注意力机制的完整计算过程，"
          "包括查询、键、值三个投影矩阵各自的作用，缩放点积的每一步，"
          "softmax 归一化为什么必需，以及多头注意力相对于单头的实际收益。"
          "接着说明位置编码的几种主流做法及其取舍，"
          "再讨论因果掩码在训练和推理阶段的差异。"
          "最后谈谈长上下文场景下注意力复杂度的瓶颈，以及业界常用的几种缓解手段各自的代价。"
          "请尽量展开，覆盖原理、公式、直觉解释和工程实践四个层面。\n")

def request(n_predict):
    body = json.dumps({"prompt": PROMPT, "n_predict": n_predict, "temperature": 0,
                       "stream": False, "cache_prompt": False,
                       "ignore_eos": True}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/completion", body,
                                 {"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=300) as r:
        d = json.loads(r.read())
    t1 = time.time()
    tm = d.get("timings", {})
    # prompt 段与 decode 段的时间边界
    p_ms = tm.get("prompt_ms", 0.0)
    return {"t0": t0, "t1": t1, "prompt_end": t0 + p_ms / 1000.0, "timings": tm}

NPRED = int(os.environ.get("NPRED", "256"))
NREQ = int(os.environ.get("NREQ", "3"))

# warmup（不计）
try:
    request(32)
except Exception as e:
    print("warmup 失败", e); sys.exit(1)

th = threading.Thread(target=monitor); th.start()
runs = []
for i in range(NREQ):
    try:
        runs.append(request(NPRED))
        print(f"  请求 {i+1}/{NREQ} 完成", flush=True)
    except Exception as e:
        print("请求失败", e); break
stop.set(); th.join()

if not runs:
    print("无有效请求"); sys.exit(1)

def collect(lo, hi):
    return [s for s in samples if lo <= s[0] <= hi]

def summ(vals, name, unit="%"):
    v = sorted(x for x in vals if x >= 0)
    if not v:
        print(f"  {name:<14} 无样本"); return None
    med = v[len(v) // 2]; mean = sum(v) / len(v)
    print(f"  {name:<14} 中位 {med:5.0f}{unit}  均值 {mean:5.1f}{unit}  p95 {v[int(len(v)*.95)]:5.0f}{unit}  n={len(v)}")
    return med

print("\n=== 分段统计 ===")
pctx, dctx = [], []
for r in runs:
    for s in collect(r["t0"], r["prompt_end"]):
        pctx.append(s)
    for s in collect(r["prompt_end"], r["t1"]):
        dctx.append(s)

print(f"[prompt eval 段] 样本 {len(pctx)}")
if pctx:
    summ([s[1] for s in pctx], "GPU")
    summ([s[2] for s in pctx], "内存控制器")
print(f"[decode 段] 样本 {len(dctx)}")
dmed = summ([s[1] for s in dctx], "GPU")
mmed = summ([s[2] for s in dctx], "内存控制器")
summ([s[3] / 1e6 for s in dctx if s[3] > 0], "功耗", "W")

json.dump({"runs": [{"tps": r["timings"]} for r in runs], "n_samples": len(samples)},
          open(os.environ.get("OUT", os.path.expanduser("~/lrn/ai/p0_decode.json")), "w"))

# 速度
tps = [r["timings"].get("predicted_per_second", 0) for r in runs]
for r in runs:
    if r["timings"].get("predicted_n", 0) < 32:
        print(f"  !! 警告：只生成 {r['timings'].get('predicted_n')} 个 token，该轮数据不可用")
p_tps = [r["timings"].get("prompt_per_second", 0) for r in runs]
print(f"\n=== 速度 ===")
print(f"  解码 {sum(tps)/len(tps):6.2f} tok/s   (各次: {[round(x,1) for x in tps]})")
print(f"  prefill {sum(p_tps)/len(p_tps):6.1f} tok/s   prompt {runs[0]['timings'].get('prompt_n')} tokens")

# 带宽推算
BW_FULL = 970.0        # mem_busy=100% 对应的 GB/s（由 torch 定标外推：845GB/s @ 87%）
W_PER_TOK = 5.94       # 每 token 理论权重读取 GB
avg_tps = sum(tps) / len(tps)
if mmed and mmed > 0 and avg_tps > 0:
    est = BW_FULL * mmed / 100.0
    print(f"\n=== 带宽账 ===")
    print(f"  解码段内存控制器 {mmed:.0f}%  →  约 {est:.0f} GB/s")
    print(f"  速度 {avg_tps:.1f} tok/s × {W_PER_TOK} GB = {avg_tps*W_PER_TOK:.0f} GB/s 理论需求")
    print(f"  → 达效率 {100*avg_tps*W_PER_TOK/BW_FULL:.1f}%（分母=970 GB/s 实测峰值）")
    print(f"  → /proc 实测流量与理论需求之比 {100*est/(avg_tps*W_PER_TOK):.0f}%")
    print(f"     （≈100% 说明没有无效流量，纯效率问题；>120% 说明有浪费性重读）")


