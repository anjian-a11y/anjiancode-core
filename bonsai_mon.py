#!/usr/bin/env python3
"""采样 amdgpu sysfs 的 GPU/内存占用率。

mem_busy_percent = 内存控制器忙碌时间占比，直接对应「DRAM 带宽被占用的比例」。
这是判断「带宽没吃满 vs 带宽被浪费」的关键证据：
  - 若 mem_busy ≈ 有效带宽/860GB/s  → 纯粹是 kernel 效率低，没浪费
  - 若 mem_busy 远超该值          → 有大量无效流量（重读/非合并访问）
"""
import sys, time, json

D = "/sys/class/drm/card1/device"
def rd(f):
    try:
        return int(open(f"{D}/{f}").read().strip())
    except Exception:
        return -1

dur = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
iv  = float(sys.argv[2]) if len(sys.argv) > 2 else 0.1
out = sys.argv[3] if len(sys.argv) > 3 else None

g, m, pw = [], [], []
t0 = time.time()
while time.time() - t0 < dur:
    g.append(rd("gpu_busy_percent"))
    m.append(rd("mem_busy_percent"))
    pw.append(rd("hwmon/hwmon0/power1_average"))
    time.sleep(iv)

def stat(a, name, unit=""):
    v = [x for x in a if x >= 0]
    if not v:
        print(f"{name}: 无数据"); return None
    v_sorted = sorted(v)
    mean = sum(v) / len(v)
    p50 = v_sorted[len(v)//2]
    p95 = v_sorted[int(len(v)*0.95)]
    print(f"{name:<16} 均值 {mean:6.1f}{unit}  中位 {p50:5.0f}{unit}  p95 {p95:5.0f}{unit}  最大 {max(v)}{unit}")
    return mean, p50, p95

print(f"采样 {len(m)} 点 / {dur:.0f}s")
r = {}
r["gpu"] = stat(g, "GPU 占用", "%")
r["mem"] = stat(m, "内存控制器占用", "%")
pwv = [x/1e6 for x in pw if x > 0]
if pwv:
    print(f"{'功耗':<16} 均值 {sum(pwv)/len(pwv):6.1f} W  最大 {max(pwv):.0f} W")
if out:
    json.dump({"gpu": r["gpu"], "mem": r["mem"], "n": len(m)}, open(out, "w"))
