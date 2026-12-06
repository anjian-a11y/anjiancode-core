#!/usr/bin/env python3
# 一句话出图（1018）：llm draw "提示词" → ComfyUI API 出图 → ~/lrn/out/comfy_out/ 并弹窗
# SDXL 线：RealVisXL_V5_Lightning + Imperfect_XL_toecurling（写实 NSFW，6 步 Lightning）
# SD1.5 线：--sd15 → RealisticVision_V51_Hyper + Realistic_Socks_SOLES（轻快，几十秒）
import json, os, re, shutil, sys, time, random, urllib.request, subprocess

API = "http://127.0.0.1:8188"
COMFY_OUT = os.path.expanduser("~/lrn/comfyui/output")
OUT = os.path.expanduser("~/draws")  # 每次生成一个子文件夹：~/draws/1018-1730_角色名/

LINES = {
    #           checkpoint, loras [(名, 强度)...], 分辨率, (steps, cfg, sampler, scheduler), clip_skip
    "sdxl":  ("RealVisXL_V5_Lightning.safetensors", [("Imperfect_XL_toecurling.safetensors", 0.8)], (832, 1216), (6, 2, "euler", "sgm_uniform"), None),
    "sd15":  ("RealisticVision_V51_Hyper.safetensors", [("Realistic_Socks_SOLES.safetensors", 0.9)], (512, 768), (6, 2, "euler", "sgm_uniform"), None),
    "anime": ("boleromix_WAI.safetensors", [("Star_Rail_251013.safetensors", 0.8), ("mixedalens_style.safetensors", 0.8), ("cunnyfunkystyle2.safetensors", 0.3)], (1024, 1536), (30, 5, "euler_ancestral", "normal"), 2),
    "anima": ("anima-aesthetic-v1.1.safetensors", [], (832, 1216), (25, 4.0, "euler", "simple"), None),
    "noob-eps": ("NoobAI-XL-v1.1.safetensors", [], (832, 1216), (25, 6.0, "dpmpp_2m", "karras"), None),
}
NEG = {
    "anime": "worst quality, low quality, bad anatomy, bad hands, watermark, text, 2koma, 4koma",
    "": "cartoon, anime, illustration, drawing, bad hands, extra fingers, deformed, blurry, watermark, text",
}


def gen(prompt, line="anime", neg=None, seed=None, lora_str=None, w=None, h=None, ckpt=None, no_lora=None, quiet=False, out_dir=None, loras=None):
    out_dir = out_dir or OUT
    _ckpt, _loras, (dw, dh), (steps, cfg, sampler, sched), cskip = LINES[line]
    loras = loras if loras is not None else _loras
    if no_lora:
        loras = [(n, s) for n, s in loras if no_lora not in n]
    ckpt = ckpt or _ckpt
    neg = neg or NEG["anime" if line in ("anime", "anima", "noob-eps") else ""]
    if lora_str is not None and loras:
        loras = [(n, float(lora_str)) for n, _ in loras]
    seed = seed if seed is not None else random.randint(0, 2**31)
    # LoRA 链式挂载：ckpt → lora1 → lora2 → ...，CLIP/model 取链尾
    m_src, c_src, v_src = ["1", 0], ["1", 1], ["1", 2]
    g = {}
    if line == "anima":  # anima 主件=DiT 无内嵌 TE/VAE，外挂 qwen TE + qwen_image VAE（键自动检测）
        g["20"] = {"class_type": "CLIPLoader",
                   "inputs": {"clip_name": "qwen_3_06b_base.safetensors", "type": "stable_diffusion"}}
        g["21"] = {"class_type": "VAELoader",
                   "inputs": {"vae_name": "qwen_image_vae_pruned_fp8.safetensors"}}
        m_src, c_src, v_src = ["1", 0], ["20", 0], ["21", 0]
    for i, (ln, st) in enumerate(loras):
        nid = str(10 + i)
        g[nid] = {"class_type": "LoraLoader", "inputs": {
            "lora_name": ln, "strength_model": st, "strength_clip": st,
            "model": m_src, "clip": c_src}}
        m_src = [nid, 0]
        if line != "anima":
            c_src = [nid, 1]  # anima：LoRA clip 通道不打 qwen TE（外挂 TE 过 LoraLoader 后 CLIP 变 None，clip 直通 CLIPLoader）
    if cskip:
        g["9"] = {"class_type": "CLIPSetLastLayer", "inputs": {"stop_at_clip_layer": -cskip, "clip": c_src}}
        c_src = ["9", 0]
    g.update({
        "1": ({"class_type": "UNETLoader", "inputs": {"unet_name": ckpt, "weight_dtype": "default"}}
              if line == "anima" else
              {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}}),
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": c_src}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": c_src}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": w or dw, "height": h or dh, "batch_size": 1}},
        "6": {"class_type": "KSampler", "inputs": {
            "seed": seed, "steps": steps, "cfg": cfg, "sampler_name": sampler, "scheduler": sched,
            "denoise": 1.0, "model": m_src, "positive": ["3", 0], "negative": ["4", 0],
            "latent_image": ["5", 0]}},
        "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": v_src}},
        "8": {"class_type": "SaveImage", "inputs": {"filename_prefix": "gen", "images": ["7", 0]}},
    })
    req = urllib.request.Request(f"{API}/prompt",
                                 data=json.dumps({"prompt": g}).encode(),
                                 headers={"Content-Type": "application/json"})
    pid = json.load(urllib.request.urlopen(req, timeout=10))["prompt_id"]
    print(f"排队 seed={seed}，采样中（SDXL 首张 ~1 分钟）...")
    t0 = time.time()
    while True:
        time.sleep(3)
        hist = json.load(urllib.request.urlopen(f"{API}/history/{pid}", timeout=10))
        if pid not in hist:
            continue
        for img in hist[pid].get("outputs", {}).get("8", {}).get("images", []):
            src = os.path.join(COMFY_OUT, img["filename"])
            os.makedirs(out_dir, exist_ok=True)
            dst = os.path.join(out_dir, img["filename"])
            shutil.copy(src, dst)
            print(f"出图 {dst}（{time.time()-t0:.0f}s）")
            if not quiet:
                subprocess.Popen(["xdg-open", dst], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return 0
        print(f"无输出帧（{time.time()-t0:.0f}s），可能 OOM/节点报错——看 /tmp/comfyui.log")
        return 1


_raw_alias = {"star": "Star_Rail_251013.safetensors", "mixedalens": "mixedalens_style.safetensors", "cunny": "cunnyfunkystyle2.safetensors", "sherry": "tachibana_sherry_il.safetensors", "anan": "natsume_anan.safetensors", "tpolika": "tlipokaV5-step1500.safetensors", "tpolika2": "tpolikaV2anima.safetensors", "maikazi": "teliboka-noob-e05.safetensors", "tlipokaIL": "teliboka-il.safetensors", "yog4in1": "yog-noobai-4in1.safetensors"}
LORA_ALIAS = {k: v for k, v in _raw_alias.items() if os.path.exists(os.path.expanduser(f"~/lrn/comfyui/models/loras/{v}"))}  # 按磁盘实存过滤：丢件的别名不进 GUI（loras 软链换血后旧名勾了就 400，实锤）
A1111_KEYS = re.compile(r'^(Steps|Sampler|Schedule type|CFG scale|Seed|Size|Model hash|Model|Clip skip|ENSD|Lora hashes|Emphasis|Version|Denoising strength|Hires upscale|Hires steps|Hires upscaler|Hires checkpoint|VAE|Style|Seed resize from|Timestep shift) *:.*$', re.M)


def parse_raw(text):
    """粘贴原文 → (prompt, neg, loras, seed, w, h)：剥 A1111 配置行/负面词/LoRA 标记，抽 seed/尺寸"""
    neg = (re.search(r'Negative prompt:\s*(.+)', text) or [None, ""])[1].strip()
    lm = re.search(r'(?:^|, )Seed:\s*(\d+)', text)
    sm = re.search(r'(?:^|, )Size:\s*(\d+)x(\d+)', text)
    loras, seen = [], set()
    for n, s in re.findall(r'<lora:([^:>]+):([\d.]+)>', text):
        for alias, fn in LORA_ALIAS.items():
            if alias in n.lower() and fn not in seen:
                loras.append((fn, float(s)))
                seen.add(fn)
                break
        else:
            print(f"跳过未知 LoRA <lora:{n}:{s}>")
    body = A1111_KEYS.sub("", text)
    body = re.sub(r'Negative prompt:.+', "", body)
    body = re.sub(r'<lora:[^>]+>', "", body)
    body = re.sub(r'\s+', ' ', body)
    body = re.sub(r'\s*,[\s,]*', ', ', body).strip().strip(',').strip()
    return body, neg, loras, (int(lm.group(1)) if lm else None), \
        (int(sm.group(1)) if sm else None), (int(sm.group(2)) if sm else None)


if __name__ == "__main__":
    args = sys.argv[1:]
    line, kw, rest, pending = "anime", {}, [], None
    p_loras = None
    for a in args:
        if a == "--sd15": line = "sd15"
        elif a == "--sdxl": line = "sdxl"
        elif a == "--anima": line = "anima"
        elif a in ("--seed", "--neg", "--lora", "--w", "--h", "--ckpt", "--no-lora", "--n"): pending = a[2:].replace("-", "_")
        elif pending: kw[pending], pending = a, None
        else: rest.append(a)
    if not rest:  # 没给 prompt → 粘贴模式（A1111 原文整段直接贴）
        print("粘贴 tags（A1111 原文整段直接贴，回车空行结束）：")
        lines = []
        while True:
            try:
                ln = input()
            except EOFError:
                break
            if not ln.strip():
                break
            lines.append(ln)
        body, pneg, p_loras, pseed, pw, ph = parse_raw("\n".join(lines))
        if not body:
            raise SystemExit("空输入")
        if pneg: kw.setdefault("neg", pneg)
        if pseed is not None: kw.setdefault("seed", str(pseed))
        if pw and ph: kw.setdefault("w", str(pw)); kw.setdefault("h", str(ph))
        rest.append(body)
        print(f"prompt：{body[:60]}...")
        print(f"LoRA：{', '.join(f'{n.split(chr(46))[0]}×{s}' for n, s in p_loras) if p_loras else '默认三件套'} | seed：{kw.get('seed', '随机')} | 负面：{'原文' if pneg else '默认'}")
    n = int(kw.get("n", 1))
    s0 = int(kw["seed"]) if "seed" in kw else None
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", " ".join(rest).split(",")[0]).strip("_")[:30] or "draw"
    run_dir = os.path.join(OUT, time.strftime("%m%d-%H%M%S") + "_" + slug)
    print(f"本次输出目录 {run_dir}")
    for i in range(n):
        gen(" ".join(rest), line=line, seed=(s0 + i if s0 is not None else None),
            quiet=(n > 1), out_dir=run_dir,
            **({"neg": kw["neg"]} if "neg" in kw else {}),
            **({"lora_str": float(kw["lora"])} if "lora" in kw else {}),
            **({"ckpt": kw["ckpt"]} if "ckpt" in kw else {}),
            **({"no_lora": kw["no_lora"]} if "no_lora" in kw else {}),
            **({"loras": p_loras} if p_loras else {}),
            **({"w": int(kw["w"])} if "w" in kw else {}), **({"h": int(kw["h"])} if "h" in kw else {}))
    if n > 1:
        subprocess.Popen(["xdg-open", run_dir], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
