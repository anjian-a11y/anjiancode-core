#!/usr/bin/env python3
import os
"""skill_vec 增量重建（1021）：扫三源 SKILL.md/自产 skill → 新 path 嵌入 → 合并 npy+meta。
旧向量复用不重嵌（qemb 18091 CPU 档不打扰 bonsai）；原子写防半损。
源: agent_skills/*.md（自产）+ code_src_extra/**/SKILL.md + bigdata2/code_src/**/SKILL.md"""
import json, os, re, sys, tempfile, urllib.request
import numpy as np

BASE = os.path.expanduser("~/lrn/ai/agent_skills/skill_vec")
SRV = os.environ.get("RAG_EMB_SRV", "http://127.0.0.1:18091")
SOURCES = [
    os.path.expanduser("~/lrn/ai/agent_skills"),          # 自产蒸馏 skill
    os.path.expanduser("~/bigdata/code_src_extra"),                 # 高星 skill 仓集散地
    os.path.expanduser("~/bigdata2/code_src"),                      # 主代码库（含本轮新仓）
    os.path.expanduser("~/lrn/ai/rag_src"),                # 安全语料仓（TGSEC/AboutSecurity/hermes 2224 条）
    os.path.expanduser("~/lrn/ai/plugins"),                # 外挂插件 skills（agentplugins spec）
]

def frontmatter(txt):
    m = re.match(r"^---\n(.*?)\n---", txt, re.S)
    if not m:
        return None
    name = re.search(r"^name:\s*(.+)$", m.group(1), re.M)
    desc = re.search(r"^description:\s*[\"']?(.+?)[\"']?\s*$", m.group(1), re.M)
    return (name.group(1).strip() if name else "",
            desc.group(1).strip() if desc else "")

def collect():
    items = []
    for i, d in enumerate(SOURCES):
        if i == 0:  # own：自产蒸馏 skill（文件名=name，跳时间戳头行取 desc）
            for fn in os.listdir(d):
                if fn.endswith(".md"):
                    txt = open(os.path.join(d, fn), encoding="utf-8", errors="ignore").read()
                    body = [l for l in txt.strip().split("\n") if l.strip() and
                            not re.match(r"^#\s*\d{4}-\d{2}-\d{2}", l)]  # 跳时间戳头行
                    items.append({"name": fn[:-3], "desc": (body[0] if body else "")[:200],
                                  "repo": "own_harvest", "path": os.path.join(d, fn)})
            continue
        for root, dirs, files in os.walk(d):
            dirs[:] = [x for x in dirs if x not in (".git", "node_modules")]
            if "SKILL.md" not in files:
                continue
            p = os.path.join(root, "SKILL.md")
            fm = frontmatter(open(p, encoding="utf-8", errors="ignore").read())
            if not fm:
                continue
            rel = os.path.relpath(root, d)
            repo = rel.split(os.sep)[0] if os.sep in rel else rel
            items.append({"name": fm[0] or os.path.basename(root),
                          "desc": fm[1][:200], "repo": repo, "path": p})
    return items

def embed(texts, bs=32):
    out = []
    for i in range(0, len(texts), bs):
        req = urllib.request.Request(
            SRV + "/v1/embeddings",
            data=json.dumps({"input": texts[i:i + bs], "model": "qwen3-emb"}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            for it in json.load(r)["data"]:
                v = np.asarray(it["embedding"], dtype=np.float32)
                out.append(v / (np.linalg.norm(v) + 1e-9))
        print(f"\r  embed {min(i + bs, len(texts))}/{len(texts)}", end="", file=sys.stderr)
    print(file=sys.stderr)
    return np.stack(out)

def main():
    items = collect()
    seen, uniq = set(), []
    for it in items:  # 同 path 去重（后源覆盖先源不重嵌：以先到为准）
        if it["path"] not in seen:
            seen.add(it["path"])
            uniq.append(it)
    old_v = old_m = None
    if os.path.exists(BASE + ".npy"):
        old_v = np.load(BASE + ".npy")
        old_m = json.load(open(BASE + "_meta.json"))
    keep = [i for i, m in enumerate(old_m) if m["path"] in seen] if old_m else []
    have = {old_m[i]["path"] for i in keep}
    fresh = [it for it in uniq if it["path"] not in have]
    print(f"扫描 {len(uniq)} 条：复用旧 {len(keep)} / 新增 {len(fresh)} / 淘汰 "
          f"{(len(old_m) - len(keep)) if old_m else 0}")
    if not fresh:
        return
    vecs = embed([f"{it['name']}: {it['desc']}" for it in fresh])
    mv, mm = (old_v[keep], [old_m[i] for i in keep]) if keep else (np.empty((0, vecs.shape[1]), np.float32), [])
    V = np.vstack([mv, vecs])
    M = mm + fresh
    t = tempfile.mktemp(dir=os.path.dirname(BASE))
    np.save(t + ".npy", V)
    json.dump(M, open(t + "_meta.json", "w"))
    os.replace(t + ".npy", BASE + ".npy")
    os.replace(t + "_meta.json", BASE + "_meta.json")
    print(f"落盘 {len(M)} 条 -> {BASE}.npy")

if __name__ == "__main__":
    main()
