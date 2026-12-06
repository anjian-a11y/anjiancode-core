#!/usr/bin/env python3
import os
"""ISNet-anime 人像抠图 → alpha 掩码（onnxruntime，无 rembg 依赖）"""
import sys

import cv2
import numpy as np
import onnxruntime as ort

MODEL = os.path.expanduser("~/lrn/ai/models/matte/isnet-anime.onnx")
INP = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/Desktop/特莉波卡官方CG/02_Death_2.png")
OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/d2_alpha.png"

so = ort.SessionOptions()
so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
ses = ort.InferenceSession(MODEL, so, providers=["CPUExecutionProvider"])
iname = ses.get_inputs()[0].name

img = cv2.imread(INP, cv2.IMREAD_COLOR)
H, W = img.shape[:2]
x = cv2.cvtColor(cv2.resize(img, (1024, 1024), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
x = x.astype(np.float32) / 255.0
x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
x = np.transpose(x, (2, 0, 1))[None]

out = ses.run(None, {iname: x})[0][0, 0]
print("原始输出范围:", round(float(out.min()), 3), "~", round(float(out.max()), 3))
if out.min() < 0 or out.max() > 1:
    out = 1.0 / (1.0 + np.exp(-out))
m = cv2.resize(out.astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR)
m = np.clip((m - 0.05) / 0.9, 0, 1)
m8 = (m * 255).astype(np.uint8)
cv2.imwrite(OUT, m8)
print(f"alpha 已存: {OUT}  覆盖比例 {(m > 0.5).mean() * 100:.1f}%")

pv = img.copy()
pv[:] = (pv * 0.25).astype(np.uint8)
fg = (img * m[..., None]).astype(np.uint8)
pv = np.maximum(pv, fg)
cv2.imwrite("/tmp/matte_preview.png", cv2.resize(pv, (W // 2, H // 2), interpolation=cv2.INTER_AREA))
