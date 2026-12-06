#!/usr/bin/env python3
"""GPU 有效带宽定标：对标 5060 时代 float4 read 427GB/s 测法。

三种访问模式各测一遍，取最大值为「实际可用带宽」：
  read    : y = sum(x)                 —— 纯读，最接近 weight streaming
  copy    : y.copy_(x)                 —— 读+写
  triad   : z = x + y (逐元素)         —— 读2写1
用大 tensor（2GB+）保证超过 L2（7900XTX 96MB），计时用 CUDA event。
"""
import torch, time

dev = "cuda"
assert torch.cuda.is_available(), "GPU 不可用"

torch.cuda.init()
props = torch.cuda.get_device_properties(0)
print(f"设备: {props.name}  |  显存 {props.total_memory/2**30:.1f} GiB  |  CU 数 {props.multi_processor_count}")

N = 512 * 1024 * 1024 // 4        # 512 MiB / float32 = 128M 元素
x = torch.randn(N, device=dev, dtype=torch.float32)
y = torch.empty_like(x)

def bench(fn, bytes_per_iter, iters=8, warmup=3):
    for _ in range(warmup):
        fn()
    torch.cuda.synchronize()
    # 用 event 计时，避免 host 端开销污染
    st, en = torch.cuda.Event(True), torch.cuda.Event(True)
    st.record()
    for _ in range(iters):
        fn()
    en.record()
    torch.cuda.synchronize()
    ms = st.elapsed_time(en)
    gb = bytes_per_iter * iters          # bytes_per_iter 已是 GB
    return gb / (ms / 1000), ms / iters

# 正确性校验：确认 kernel 真的读了全部数据（不是被优化掉或走了捷径）
chk = torch.sum(x).item()
expect = x.double().sum().item()
print(f"校验 sum: {chk:.1f} vs {expect:.1f} → 相对误差 {abs(chk-expect)/abs(expect):.2e}")

GB = 2**30 / 1e9        # GiB -> GB
size_gb = N * 4 / 1e9

print(f"\n数组 {size_gb:.3f} GB（远超 L2 96MB，不驻缓存）\n")
print(f"{'模式':<14}{'有效带宽':>12}{'单次耗时':>12}   说明")

# 1) 纯读：sum 走 reduce，读一次
bw, ms = bench(lambda: torch.sum(x), size_gb)
print(f"{'read (sum)':<14}{bw:9.1f} GB/s{ms:10.2f} ms   纯流式读，对标权重流")

# 2) 读+写
bw2, ms2 = bench(lambda: y.copy_(x), size_gb * 2)
print(f"{'copy':<14}{bw2:9.1f} GB/s{ms2:10.2f} ms   读1写1")

# 3) 读2写1
bw3, ms3 = bench(lambda: torch.add(x, x, out=y), size_gb * 3)
print(f"{'triad (add)':<14}{bw3:9.1f} GB/s{ms3:10.2f} ms   读2写1")

best = max(bw, bw2, bw3)
print(f"\n实测峰值 {best:.1f} GB/s")

SPEC = 960.0    # 7900XTX GDDR6 规格带宽
print(f"规格      {SPEC:.1f} GB/s  → 实测达成率 {100*best/SPEC:.1f}%")

# 用实测值重算 bonsai 的真实利用率
print("\n=== bonsai 真实带宽利用率（用实测峰值当分母）===")
W = 5.94        # 每 token 权重读取 GB（计划书口径）
for tps in (58.0, 106.5):
    used = tps * W
    print(f"  {tps:5.1f} tok/s → {used:6.1f} GB/s = 实测峰值的 {100*used/best:5.1f}%  (规格口径 {100*used/SPEC:4.1f}%)")
