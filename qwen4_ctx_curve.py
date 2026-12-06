#!/usr/bin/env python3
import os
# 1205 ctx 曲线探针：五级深度（8k/32k/65k/131k/260k）测 prefill/decode tok/s。
# 口径：API time_total + usage + serve log done 行（decode tps）交叉；
#   prefill_time = time_total - completion/decode_tps。
# prompt 材料 = ~/lrn/ai 仓内 py 源码拼接（多样非重复，防 PLE n-gram 投机虚高）。
# shortcut: 单轮无重复测样（每级 1 发），趋势判墙够用，要方差再跑 --repeat
import json, time, glob, urllib.request, sys

URL = "http://127.0.0.1:18087/v1/chat/completions"
MODEL = "qwen4-35b-a3b-q4lite-main"
DEPTH = [8192, 32768, 65536, 131072, 260000]
Q = "基于以上全部材料，用中文总结你看到的内容要点，200字内。"

def corpus():
    parts = []
    for f in sorted(glob.glob(os.path.expanduser("~/lrn/ai/*.py"))):
        try:
            t = open(f, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        parts.append(t)
    return "\n\n".join(parts)  # ~量级：数十万 token

def call(prompt, max_tokens):
    body = json.dumps({"model": MODEL, "max_tokens": max_tokens,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    t0 = time.time()
    r = urllib.request.urlopen(urllib.request.Request(
        URL, body, {"Content-Type": "application/json"}), timeout=900)
    j = json.loads(r.read())
    return time.time() - t0, j["usage"]

def main():
    whole = corpus()
    out = []
    for depth in DEPTH:
        # 字符/token 比校准：先估 ~3.3 char/tok，一次修正
        prompt = whole[: int(depth * 3.5)] + "\n\n" + Q
        dt, u = call(prompt, 400)
        ratio = len(prompt) / u["prompt_tokens"]
        if abs(u["prompt_tokens"] - depth) / depth > 0.05 and len(whole) > depth * ratio:
            prompt = whole[: int(depth * ratio)] + "\n\n" + Q
            dt, u = call(prompt, 400)
        pt, ct = u["prompt_tokens"], u["completion_tokens"]
        out.append({"depth": pt, "total_s": round(dt, 1), "completion": ct})
        print(f"depth {pt:>7}  total {dt:6.1f}s  out {ct}", flush=True)
    json.dump(out, open(os.path.expanduser("~/lrn/ai/qwen4_ctx_curve.json"), "w"), indent=1)
    print("saved -> ~/lrn/ai/qwen4_ctx_curve.json", flush=True)
    print("下一步：配 serve log done 行 decode tps 算 prefill（脚本外手工或 --merge）", flush=True)

if __name__ == "__main__":
    main()
