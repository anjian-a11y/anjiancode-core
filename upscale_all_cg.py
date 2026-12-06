#!/usr/bin/env python3
"""批量 ESRGAN 4x 放大 8 张官方 CG → 4K/1440p 交付"""
import glob
import json
import os
import shutil
import subprocess
import time

import requests

API = "http://127.0.0.1:8188"
MODEL = os.environ.get("UP_MODEL", "RealESRGAN_x4plus_anime_6B.pth")
TAG = os.environ.get("UP_TAG", "画质提升")
SRC = sorted(glob.glob(os.path.expanduser("~/Desktop/特莉波卡官方CG/*.png")))
OUT = os.path.expanduser(f"~/Desktop/特莉波卡官方CG_{TAG}")
os.makedirs(OUT, exist_ok=True)

WF = {
    "1": {"class_type": "LoadImage", "inputs": {"image": "tmp_up.png", "upload": "image"}},
    "2": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": MODEL}},
    "3": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["2", 0], "image": ["1", 0]}},
    "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": "upscale/batch"}},
}

for i, p in enumerate(SRC, 1):
    name = os.path.splitext(os.path.basename(p))[0]
    shutil.copy(p, os.path.expanduser("~/lrn/comfyui/input/tmp_up.png"))
    r = requests.post(f"{API}/prompt", json={"prompt": WF}, timeout=30).json()
    pid = r["prompt_id"]
    for _ in range(600):
        h = requests.get(f"{API}/history/{pid}", timeout=30).json()
        if pid in h:
            break
        time.sleep(1)
    imgs = h[pid]["outputs"]["4"]["images"]
    src = os.path.join(os.path.expanduser("~/lrn/comfyui/output"), imgs[0]["subfolder"], imgs[0]["filename"])
    dst4k = os.path.join(OUT, f"{name}_4K.png")
    dst2k = os.path.join(OUT, f"{name}_2560x1440.png")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", "scale=3840:2160:flags=lanczos", dst4k], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", "scale=2560:1440:flags=lanczos", dst2k], check=True)
    print(f"[{i}/{len(SRC)}] {name} → 4K+1440p", flush=True)
print("全部完成:", OUT)
