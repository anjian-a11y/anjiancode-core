#!/usr/bin/env python3
"""官方 CG → 2.5D 波动壁纸（纯程序化，无模型依赖）
深度用图像启发式估计：局部清晰度 + 纵向渐变 + 中心显著性，重平滑后做视差。
所有运动都是 sin(2πt) 的周期函数，t=0 与 t=1 完全一致 → 无缝循环。
"""
import math
import os
import subprocess
import sys

import cv2
import numpy as np

SRC = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/Desktop/特莉波卡官方CG/02_Death_2.png")
OUT = os.path.expanduser(sys.argv[2] if len(sys.argv) > 2 else "~/Desktop/特莉波卡壁纸_D2_花海_1440p.mp4")
W, H = 2560, 1440
FPS, DUR = 30, 10
NF = FPS * DUR

img = cv2.imread(SRC, cv2.IMREAD_COLOR)
if img is None:
    sys.exit(f"读不到: {SRC}")
img = cv2.resize(img, (W, H), interpolation=cv2.INTER_LANCZOS4)
_b = cv2.GaussianBlur(img, (0, 0), 2.0)
img = cv2.addWeighted(img, 1.28, _b, -0.28, 0)  # 轻锐化，抵消放大软化

gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

# ---------- 深度：单调纵向（下近上远）+ 轻度细节修正 ----------
gx, gy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
xn, yn = gx / (W - 1), gy / (H - 1)

d = 0.88 * np.power(yn, 0.9)
d = cv2.GaussianBlur(d.astype(np.float32), (0, 0), 60)
d = np.clip((d - d.min()) / (d.max() - d.min()), 0, 1)

# ---------- 人物定位权重：细节密度加权质心 + 高斯罩（平滑，无硬边）----------
det = np.abs(cv2.Laplacian(gray, cv2.CV_32F, ksize=3))
det = cv2.GaussianBlur(det, (0, 0), 4)
det_n = det / (np.percentile(det, 99.5) + 1e-6)
w_det = np.clip(det_n - 0.15, 0, 1) * np.clip((gray - 0.30) / 0.45, 0, 1)  # 细节 × 亮度：人物苍白高光，背景暗叶被压掉
tot = w_det.sum() + 1e-6
cx = float((w_det * xn).sum() / tot) * W
cy = float((w_det * yn).sum() / tot) * H
sig_x, sig_y = 0.16 * W, 0.26 * H
w_sub = np.exp(-(((gx - cx) ** 2) / (2 * sig_x ** 2) + ((gy - cy) ** 2) / (2 * sig_y ** 2))).astype(np.float32)
w_sub = (w_sub - w_sub.min()) / (w_sub.max() - w_sub.min())
print(f"人物中心: ({cx:.0f},{cy:.0f})  占总面积比例: {(w_sub>0.5).mean()*100:.1f}%")

# ---------- 浮尘粒子（深度随视差，周期正弦漂移）----------
rng = np.random.default_rng(20261117)
NPART = 90
p_x = rng.uniform(0, W, NPART)
p_y = rng.uniform(0, H, NPART)
p_d = rng.uniform(0.25, 1.0, NPART)
p_r = rng.uniform(2.0, 6.5, NPART) * p_d
p_ph = rng.uniform(0, 2 * math.pi, NPART)
p_a = rng.uniform(0.06, 0.22, NPART) * (0.5 + p_d)
p_ax = rng.uniform(18, 55, NPART) * p_d
p_ay = rng.uniform(8, 26, NPART) * p_d

_sprites = {}


def sprite(r):
    key = round(r, 1)
    if key not in _sprites:
        s = int(math.ceil(r * 3)) * 2 + 1
        y_, x_ = np.mgrid[0:s, 0:s]
        c = s // 2
        _sprites[key] = np.exp(-(((x_ - c) ** 2 + (y_ - c) ** 2) / (2 * (r * 0.62) ** 2))).astype(np.float32)
    return _sprites[key]


def render(t):
    th = 2 * math.pi * t
    s = math.sin(th)
    # 1) 背景：单向平移（所有像素同向，近层幅度大）——不产生径向挤压感
    bg_dx = 14.0 * d * s
    bg_dy = 4.0 * d * math.sin(2 * th + 0.7)
    # 2) 人物：绕自身中心的局部径向呼吸（幅度 0.35%，仅人物罩内生效）
    k = 0.0085 * math.sin(th + 0.9)
    sub_dx = k * (gx - cx) * w_sub
    sub_dy = (k * 0.8 * (gy - cy) + 2.6 * math.sin(th + 1.4)) * w_sub
    mx = gx + bg_dx + sub_dx
    my = gy + bg_dy + sub_dy
    bg = cv2.remap(img, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)

    fr = bg.astype(np.float32)

    # 光晕呼吸（整体亮度 + 暖度轻微起伏）
    lum = 1.0 + 0.017 * math.sin(th + 0.35)
    fr *= lum
    fr[..., 2] *= 1.0 + 0.010 * math.sin(th + 1.9)  # R 通道：暖度
    fr[..., 0] *= 1.0 - 0.008 * math.sin(th + 1.9)

    # 浮尘/花瓣光点：x 随深度视差左右漂，y 缓慢起伏
    for i in range(NPART):
        x = p_x[i] + p_ax[i] * math.sin(th + p_ph[i]) + 12.0 * p_d[i] * math.sin(th)
        y = p_y[i] + p_ay[i] * math.sin(2 * th + p_ph[i] * 1.7)
        x = int(x) % W
        y = int(y) % H
        sp = sprite(p_r[i])
        s = sp.shape[0]
        h0, h1 = max(0, y - s // 2), min(H, y - s // 2 + s)
        w0, w1 = max(0, x - s // 2), min(W, x - s // 2 + s)
        if h0 >= h1 or w0 >= w1:
            continue
        sy0, sx0 = h0 - (y - s // 2), w0 - (x - s // 2)
        patch = sp[sy0:sy0 + (h1 - h0), sx0:sx0 + (w1 - w0)]
        a = p_a[i] * (0.55 + 0.45 * math.sin(2 * th + p_ph[i]))
        for c, tint in ((0, 0.92), (1, 0.96), (2, 1.0)):  # 冷白偏蓝
            fr[h0:h1, w0:w1, c] += patch * a * 255.0 * tint

    return np.clip(fr, 0, 255).astype(np.uint8)


if "--preview" in sys.argv:
    pv = render(0.25)
    dbg = np.hstack([
        cv2.cvtColor((d * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR),
        cv2.cvtColor((w_sub * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR),
        pv,
    ])
    dbg = cv2.resize(dbg, (dbg.shape[1] // 3, dbg.shape[0] // 3), interpolation=cv2.INTER_AREA)
    cv2.imwrite("/tmp/w25d_preview.png", dbg)
    print("预览: /tmp/w25d_preview.png  左=深度 中=人物呼吸罩 右=成片")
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
