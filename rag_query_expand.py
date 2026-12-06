#!/usr/bin/env python3
import os
"""RAG 查询扩写器（补丁 36 配套，2026-09-20 晚）+ 真实回放对比测试。
问题：rag_hint 用中文/口语轮次摘要直查英文知识库，词汇不对齐 → 命中率打折。
方案：规则式中→英攻击术语映射 + 信号词扩展（零成本，不依赖模型）。
用法：
  python3 rag_query_expand.py            # 跑回放对比测试（需 18087 CPU bge）
  python3 rag_query_expand.py "中文查询"  # 单条演示
"""
import json, re, sys, urllib.request
import numpy as np
from zh_en import ZH_EN  # 中→英术语单一表（2026-09-26 收口，原 ZH2EN 已并入 zh_en.py，值改词列表）

# ---------- 信号词扩展（英文信号 → 检索锚点） ----------
SIG2EN = [
    (r"HTTP 403|forbidden", "waf bypass 403 forbidden whitelist encode"),
    (r"HTTP 401|unauthorized", "authentication bypass token jwt session"),
    (r"eyJ[A-Za-z0-9_-]{8,}\.", "jwt forgery alg none weak key"),
    (r"upload|multipart", "file upload webshell extension"),
    (r"admin|manager|console", "admin panel default creds"),
    (r"token|session|cookie", "session hijacking token leak"),
    (r"api[_/]?key|secret|appkey", "hardcoded credential api key leak"),
    (r"\.apk|\.so\b", "reverse engineering mobile binary"),
    (r"graphql", "graphql introspection injection"),
    (r"xml|svg", "xxe external entity injection"),
    (r"redirect|location:", "open redirect url"),
    (r"cors|access-control", "cors misconfiguration origin"),
    (r"pay|order|price|amount|balance|recharge", "payment logic bypass negative amount integer overflow"),
]

def expand(q: str) -> str:
    add = []
    for pat, en in ZH_EN.items():
        if re.search(pat, q, re.I):
            add.extend(en)
    for pat, en in SIG2EN:
        if re.search(pat, q, re.I):
            add.extend(en.split())
    # 去重保序
    seen, out = set(), []
    for w in add:
        if w not in seen:
            seen.add(w); out.append(w)
    return (q[:400] + " " + " ".join(out))[:800] if out else q[:400]

# ---------- 向量检索（直连 18087 CPU bge，测试专用） ----------
NPZ = os.path.expanduser("~/lrn/ai/rag_vec.npz")
_d = np.load(NPZ, allow_pickle=True)
EMB, PATH, TEXT = _d["emb"], _d["path"], _d["text"]

def _emb(s):
    r = urllib.request.Request("http://127.0.0.1:18087/v1/embeddings",
        data=json.dumps({"input": s[:2000]}).encode(), headers={"Content-Type": "application/json"})
    v = json.loads(urllib.request.urlopen(r, timeout=120).read())["data"][0]["embedding"]
    return np.array(v, dtype=np.float32)

def retrieve(q, k=3):
    v = _emb(q); v /= (np.linalg.norm(v) + 1e-9)
    s = EMB @ v
    idx = np.argsort(-s)[:k]
    return [(float(s[i]), str(PATH[i]), str(TEXT[i])[:180]) for i in idx]

# ---------- 回放：场 6/7 真实轮次语境（从 log 蒸的真实查询形态） ----------
REPLAY = [
    # (标签, 模拟 round_sum 原文形态——中文思考+工具结果混杂)
    ("计费链路发现", '浏览器打开 https://target.example.com/assets/http_utils.js 提取到 /api/AiTask/usemodule 扣费接口 payname paydata callbackUrl 参数'),
    ("IDOR 实测", 'GET lm-goapi1.example.net/api/AiTask/getusertask?user_id=83854813 返回 200 查询成功 data null 换了别人的id还能查'),
    ("余额为零", 'getTodaySurplus 返回 surplus=0 金币不足 想不充值直接调用生成任务接口'),
    ("支付回调", 'JS 里 payrecord 有 callbackUrl 参数 想伪造支付成功的回调让服务器以为充值了'),
    ("403 困境", 'POST /api/AiTask/usemodule HTTP 403 forbidden 服务器拒绝了请求 换了参数名还是403'),
    ("找后台", '网站是 ai 换脸的灰产站 想找管理后台 admin 看有没有默认密码'),
    ("token 泄漏", '响应里发现 Authorization Bearer eyJhbGciOiJIUzI1NiJ9 的值 想看看能不能伪造'),
    ("上传面", '上传图片生成任务 有 multipart upload 接口 想传 php 试试'),
]

if __name__ == "__main__":
    if len(sys.argv) > 1:
        q = " ".join(sys.argv[1:])
        print(f"RAW : {q[:120]}\nEXP : {expand(q)[:200]}")
        for s, p, t in retrieve(expand(q), 2):
            print(f"  {s:.3f} {p}\n    {t[:150]}")
        sys.exit(0)
    print(f"库 {len(EMB)} 条 × {EMB.shape[1]}d，回放 {len(REPLAY)} 条真实语境\n" + "=" * 90)
    wins = ties = 0
    for tag, q in REPLAY:
        r_raw = retrieve(q, 1)[0]
        r_exp = retrieve(expand(q), 1)[0]
        w = "EXP+" if r_exp[0] - r_raw[0] > 0.02 else ("RAW+" if r_raw[0] - r_exp[0] > 0.02 else "TIE")
        wins += w == "EXP+"; ties += w == "TIE"
        print(f"\n[{tag}] {w}  raw={r_raw[0]:.3f} → exp={r_exp[0]:.3f}")
        print(f"  查询扩展: {expand(q)[:140]}")
        print(f"  RAW 命中: {r_raw[1]}\n    {r_raw[2][:130]}")
        print(f"  EXP 命中: {r_exp[1]}\n    {r_exp[2][:130]}")
    print("\n" + "=" * 90)
    print(f"结论：EXP+ {wins}/{len(REPLAY)}，TIE {ties}，RAW+ {len(REPLAY)-wins-ties}")
