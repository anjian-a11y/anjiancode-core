#!/usr/bin/env python3
"""官方 CG → 分层 2.5D 波动壁纸（人物层 / 背景层 / 粒子层）
人物层用 ISNet-anime alpha 独立做呼吸与浮动，背景层做深度视差，二者彻底解耦。
所有运动为 sin(2πt) 周期函数 → 首尾数学一致，无缝循环。
"""
import math
import os
import subprocess
import sys

import cv2
import numpy as np

SRC = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/Desktop/特莉波卡官方CG/02_Death_2.png")
OUT = os.path.expanduser(sys.argv[2] if len(sys.argv) > 2 else "~/Desktop/特莉波卡壁纸_D2_花海_1440p_v2.mp4")
ALPHA = os.path.expanduser(sys.argv[3] if len(sys.argv) > 3 else "/tmp/d2_alpha.png")
W, H = 2560, 1440
FPS, DUR = 30, 10
NF = FPS * DUR

img = cv2.imread(SRC, cv2.IMREAD_COLOR)
img = cv2.resize(img, (W, H), interpolation=cv2.INTER_LANCZOS4)
_b = cv2.GaussianBlur(img, (0, 0), 2.0)
img = cv2.addWeighted(img, 1.28, _b, -0.28, 0)

# ---------- 人物层 alpha ----------
a = cv2.imread(ALPHA, cv2.IMREAD_GRAYSCALE)
a = cv2.resize(a, (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255.0
a = np.clip((a - 0.02) / 0.80, 0, 1)  # 提高不透明，压掉半透明拖尾
a = np.clip(a * 1.15, 0, 1)
alpha = cv2.GaussianBlur(a, (0, 0), 22)[..., None].astype(np.float32)  # 大幅羽化：形变权重渐变，否则边界出现 4px 错位环

gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
ys, xs = np.nonzero(a > 0.5)
cx, cy = float(xs.mean()), float(ys.mean())
print(f"人物质心 ({cx:.0f},{cy:.0f})  alpha>0.5 占 {(a > 0.5).mean() * 100:.1f}%")

# ---------- 背景底板：直接沿用原图（不 inpaint，避免灰色补洞） ----------
bg_plate = img

# ---------- 深度（背景用，单调纵向）----------
gx, gy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
yn = gy / (H - 1)
d = cv2.GaussianBlur((0.9 * np.power(yn, 0.9)).astype(np.float32), (0, 0), 60)
d = np.clip((d - d.min()) / (d.max() - d.min()), 0, 1)

# ---------- 粒子 ----------
rng = np.random.default_rng(20261117)
NP = 90
p_x, p_y = rng.uniform(0, W, NP), rng.uniform(0, H, NP)
p_d, p_r = rng.uniform(0.25, 1.0, NP), rng.uniform(2.0, 6.5, NP)
p_ph, p_a = rng.uniform(0, 2 * math.pi, NP), rng.uniform(0.05, 0.20, NP)
p_ax, p_ay = rng.uniform(18, 55, NP) * p_d, rng.uniform(8, 26, NP) * p_d

# ---------- 前景散景花瓣（近景压缩感，影院级动态的关键）----------
NFG = 20
f_x = rng.uniform(-0.1 * W, 1.1 * W, NFG)
f_y = rng.uniform(0.55 * H, 1.05 * H, NFG)
f_r = rng.uniform(45, 150, NFG)
f_a = rng.uniform(0.035, 0.085, NFG)
f_ph = rng.uniform(0, 2 * math.pi, NFG)
f_ax = rng.uniform(26, 55, NFG)
_sp = {}


def sprite(r):
    key = round(r, 1)
    if key not in _sp:
        s = int(math.ceil(r * 3)) * 2 + 1
        yy_, xx_ = np.mgrid[0:s, 0:s]
        c = s // 2
        _sp[key] = np.exp(-(((xx_ - c) ** 2 + (yy_ - c) ** 2) / (2 * (r * 0.62) ** 2))).astype(np.float32)
    return _sp[key]


def render(t):
    th = 2 * math.pi * t
    # 屏幕完全静止：不再做任何全局位移/变焦
    base = img.astype(np.float32)

    # 1) 人物呼吸：上半身（肩/胸）上下起伏 + 头部极轻跟随；不做整体缩放
    up_w = alpha[..., 0] * np.clip((0.80 * H - gy) / (0.45 * H), 0.0, 1.0) ** 1.4
    breath = -3.4 * math.sin(th)
    dy_sub = breath * up_w
    # 胸腔横向微扩（仅 0.35%，随吸气）
    dx_sub = 0.0035 * (gx - cx) * up_w * math.sin(th + math.pi / 2)

    # 2) 花海风摆：行进波（波长 700px），只作用在非人物区域
    w_fl = (1.0 - alpha[..., 0]) * np.clip((gy - 0.30 * H) / (0.65 * H), 0.0, 1.0) ** 1.2
    k = 2 * math.pi / 700.0
    dx_fl = 11.0 * np.sin(k * gx + th) * w_fl + 4.0 * np.sin(1.7 * k * gx - 2 * th + 1.1) * w_fl
    dy_fl = 3.5 * np.sin(k * gx + th + 0.9) * w_fl

    mx = gx + dx_sub + dx_fl
    my = gy + dy_sub + dy_fl
    fr = cv2.remap(base, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)

    # 光晕呼吸
    fr *= 1.0 + 0.026 * math.sin(th + 0.35)
    fr[..., 2] *= 1.0 + 0.016 * math.sin(th + 1.9)
    fr[..., 0] *= 1.0 - 0.012 * math.sin(th + 1.9)

    # 前景散景（近景层：大幅慢移 + 强模糊，制造景深与"活着"的观感）
    for i in range(NFG):
        x = (f_x[i] + f_ax[i] * math.sin(th + f_ph[i]) + 18.0 * math.sin(2 * th + f_ph[i])) % (W * 1.2) - 0.1 * W
        y = f_y[i] + 7.0 * math.sin(th + f_ph[i] * 0.7)
        sp = sprite(f_r[i])
        s2 = sp.shape[0]
        xi, yi = int(x), int(y)
        h0, h1 = max(0, yi - s2 // 2), min(H, yi - s2 // 2 + s2)
        w0, w1 = max(0, xi - s2 // 2), min(W, xi - s2 // 2 + s2)
        if h0 >= h1 or w0 >= w1:
            continue
        sy0, sx0 = h0 - (yi - s2 // 2), w0 - (xi - s2 // 2)
        patch = sp[sy0:sy0 + (h1 - h0), sx0:sx0 + (w1 - w0)][..., None]
        al = f_a[i] * (0.7 + 0.3 * math.sin(th + f_ph[i]))
        fr[h0:h1, w0:w1] = fr[h0:h1, w0:w1] * (1 - patch * al) + patch * al * 255.0

    # 粒子
    for i in range(NP):
        x = int((p_x[i] + p_ax[i] * math.sin(th + p_ph[i]) + 10.0 * p_d[i] * math.sin(th)) % W)
        y = int((p_y[i] + p_ay[i] * math.sin(2 * th + p_ph[i] * 1.7)) % H)
        sp = sprite(p_r[i])
        s2 = sp.shape[0]
        h0, h1 = max(0, y - s2 // 2), min(H, y - s2 // 2 + s2)
        w0, w1 = max(0, x - s2 // 2), min(W, x - s2 // 2 + s2)
        if h0 >= h1 or w0 >= w1:
            continue
        sy0, sx0 = h0 - (y - s2 // 2), w0 - (x - s2 // 2)
        patch = sp[sy0:sy0 + (h1 - h0), sx0:sx0 + (w1 - w0)]
        al = p_a[i] * (0.55 + 0.45 * math.sin(2 * th + p_ph[i]))
        fr[h0:h1, w0:w1, 0] += patch * al * 235.0
        fr[h0:h1, w0:w1, 1] += patch * al * 245.0
        fr[h0:h1, w0:w1, 2] += patch * al * 255.0

    return np.clip(fr, 0, 255).astype(np.uint8)


if "--preview" in sys.argv:
    pv = render(0.3)
    vis = np.hstack([
        cv2.cvtColor(((alpha[..., 0]) * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR),
        cv2.cvtColor((d * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR),
        pv,
    ])
    vis = cv2.resize(vis, (vis.shape[1] // 3, vis.shape[0] // 3), interpolation=cv2.INTER_AREA)
    cv2.imwrite("/tmp/wlayers_preview.png", vis)
    cv2.imwrite("/tmp/wlayers_frame.png", pv)
    print("预览: /tmp/wlayers_preview.png")
    sys.exit(0)

ff = subprocess.Popen(
    ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
     "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
     "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
     "-movflags", "+faststart", OUT],
    stdin=subprocess.PIPE)
for i in range(NF):
    ff.stdin.write(render(i / NF).tobytes())
    if i % 60 == 0:
        print(f"frame {i}/{NF}", flush=True)
ff.stdin.close()
ff.wait()
print("输出:", OUT, os.path.getsize(OUT) // 1024, "KB")
