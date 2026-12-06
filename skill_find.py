#!/usr/bin/env python3
"""skill 向量检索：query → top-k skill（复用 qwen3-emb 18091，与 rag_code 同款）"""
import json, os, sys, urllib.request
import numpy as np

BASE = os.path.expanduser("~/lrn/ai/agent_skills/skill_vec")
FB = os.path.expanduser("~/lrn/ai/agent_skills/skill_fb.json")  # 采纳反馈账本
SRV = os.environ.get("RAG_EMB_SRV", "http://127.0.0.1:18091")
_V = _M = None


def _load():
    global _V, _M
    if _V is None:
        _V = np.load(BASE + ".npy")
        _M = json.load(open(BASE + "_meta.json"))
    return _V, _M


def find(q, k=8):
    V, M = _load()
    req = urllib.request.Request(
        SRV + "/v1/embeddings",
        data=json.dumps({"input": [q], "model": "qwen3-emb"}).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        e = np.asarray(json.load(r)["data"][0]["embedding"], dtype=np.float32)
    e /= np.linalg.norm(e) + 1e-9
    s = V @ e
    try:  # 采纳反馈环（1020 推≠吃闭环）：采纳+0.15/次封顶0.5；推≥3 零采纳 -0.1
        fb = json.load(open(FB))
        adj = {p: min(0.15 * a, 0.5) - (0.1 if u >= 3 and a == 0 else 0.0)
               for p, (a, u) in fb.items()}
        s = s + np.array([adj.get(m["path"], 0.0) for m in M], dtype=np.float32)
    except (OSError, ValueError):
        pass
    return [dict(M[i], score=float(s[i])) for i in np.argsort(-s)[:k]]


if __name__ == "__main__":
    for r in find(" ".join(sys.argv[1:]), 8):
        print(f"{r['score']:.3f} {r['name']} | {r['desc'][:90]} | {r['path']}")
