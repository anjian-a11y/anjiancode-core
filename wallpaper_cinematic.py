#!/usr/bin/env python3
"""官方 CG → 影院级动态壁纸（正确做法：底图零形变，动的是上层元素）

层次：① 底图（逐像素静止，绝不 remap）② 光晕呼吸 ③ 浮游花瓣/光尘（独立图层，正弦周期 → 无缝）
所有运动都是 sin(2πt) 周期函数，首尾数学一致。
"""
import math
import os
import subprocess
import sys

import cv2
import numpy as np

SRC = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/Desktop/特莉波卡官方CG/02_Death_2.png")
OUT = os.path.expanduser(sys.argv[2] if len(sys.argv) > 2 else "~/Desktop/特莉波卡壁纸_D2_花海_1440p_v6.mp4")
W, H = 2560, 1440
FPS, DUR = 30, 10
NF = FPS * DUR

img = cv2.imread(SRC, cv2.IMREAD_COLOR)
img = cv2.resize(img, (W, H), interpolation=cv2.INTER_LANCZOS4)
_b = cv2.GaussianBlur(img, (0, 0), 2.0)
img = cv2.addWeighted(img, 1.28, _b, -0.28, 0)
base = img.astype(np.float32)

rng = np.random.default_rng(20261117)

# ---------- 浮游花瓣（花瓣形，带旋转，纯悬浮无位移漂移）----------
NPT = 26
t_x = rng.uniform(0, W, NPT)
t_y = rng.uniform(0.05 * H, H, NPT)
t_r = rng.uniform(9, 28, NPT)
t_ang = rng.uniform(0, math.pi, NPT)
t_a = rng.uniform(0.24, 0.55, NPT)
t_ph = rng.uniform(0, 2 * math.pi, NPT)
t_ax = rng.uniform(20, 60, NPT)
t_ay = rng.uniform(12, 34, NPT)
t_warm = rng.uniform(0, 1, NPT)

# ---------- 光尘（小光点）----------
NM = 70
m_x = rng.uniform(0, W, NM)
m_y = rng.uniform(0, H, NM)
m_r = rng.uniform(2.0, 7.0, NM)
m_a = rng.uniform(0.06, 0.22, NM)
m_ph = rng.uniform(0, 2 * math.pi, NM)
m_ax = rng.uniform(14, 46, NM)
m_ay = rng.uniform(10, 30, NM)


def petal(r, ang):
    s = int(r * 2.8) + 3
    yy, xx = np.mgrid[0:s, 0:s].astype(np.float32)
    c = (s - 1) / 2.0
    u = (xx - c) * math.cos(ang) + (yy - c) * math.sin(ang)
    v = -(xx - c) * math.sin(ang) + (yy - c) * math.cos(ang)
    d2 = (u / r) ** 2 + (v / (r * 0.55)) ** 2
    return np.clip(1.0 - d2, 0, 1) ** 1.4


_blob_cache = {}


def blob(r):
    k = round(r, 1)
    if k not in _blob_cache:
        s = int(math.ceil(r * 3)) * 2 + 1
        yy, xx = np.mgrid[0:s, 0:s].astype(np.float32)
        c = s // 2
        _blob_cache[k] = np.exp(-(((xx - c) ** 2 + (yy - c) ** 2) / (2 * (r * 0.6) ** 2))).astype(np.float32)
    return _blob_cache[k]


def stamp(fr, m, x, y, color, a):
    s = m.shape[0]
    xi, yi = int(x), int(y)
    h0, h1 = max(0, yi - s // 2), min(H, yi - s // 2 + s)
    w0, w1 = max(0, xi - s // 2), min(W, xi - s // 2 + s)
    if h0 >= h1 or w0 >= w1:
        return
    sy0, sx0 = h0 - (yi - s // 2), w0 - (xi - s // 2)
    p = m[sy0:sy0 + (h1 - h0), sx0:sx0 + (w1 - w0)][..., None] * a
    fr[h0:h1, w0:w1] = fr[h0:h1, w0:w1] * (1 - p) + p * np.array(color, np.float32)


def render(t):
    th = 2 * math.pi * t
    fr = base.copy()  # 底图零形变

    # 光晕呼吸（整体亮度/色温，属"光"，不属"形"）
    fr *= 1.0 + 0.022 * math.sin(th + 0.35)
    fr[..., 2] *= 1.0 + 0.014 * math.sin(th + 1.9)

    # 光尘
    for i in range(NM):
        x = m_x[i] + m_ax[i] * math.sin(th + m_ph[i])
        y = m_y[i] + m_ay[i] * math.sin(2 * th + m_ph[i] * 1.6)
        a = m_a[i] * (0.45 + 0.55 * math.sin(2 * th + m_ph[i]))
        stamp(fr, blob(m_r[i]), x, y, (250, 248, 255), max(0.0, a))

    # 浮游花瓣
    for i in range(NPT):
        x = t_x[i] + t_ax[i] * math.sin(th + t_ph[i])
        y = t_y[i] + t_ay[i] * math.sin(2 * th + t_ph[i] * 1.3 + 0.7)
        ang = t_ang[i] + 0.45 * math.sin(th + t_ph[i])
        a = t_a[i] * (0.55 + 0.45 * math.sin(th + t_ph[i] * 2.1))
        c = (255, 246, 250) if t_warm[i] > 0.5 else (246, 250, 255)
        stamp(fr, petal(t_r[i], ang), x, y, c, max(0.0, a))

    return np.clip(fr, 0, 255).astype(np.uint8)


if "--preview" in sys.argv:
    pv = render(0.35)
    cv2.imwrite("/tmp/wcin_frame.png", pv)
    cv2.imwrite("/tmp/wcin_preview.png", cv2.resize(pv, (W // 3, H // 3), interpolation=cv2.INTER_AREA))
    print("预览: /tmp/wcin_preview.png")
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
