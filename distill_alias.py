#!/usr/bin/env python3
import os
""" bonsai 离线蒸馏仓别名表：624 仓 → repo_alias.json
LLM 先验一次性烧进静态表（llvm-project→[llvm, llvm compiler]），
运行时 rag_code 查表并入 hit_repos，零延迟零显存零外网。
幻觉免疫：alias 进表前必须匹配 repos 组件（全等/前缀），编造的自动丢弃。
快答模式：alias 抽取是知识型短任务，think 模式 5000 tok CoT 烧不起 31 批。
"""
import json, sqlite3, time, urllib.request

DB = os.path.expanduser("~/bigdata2/rag_code/code.db")
OUT = os.path.expanduser("~/bigdata2/rag_code/repo_alias.json")
BATCH = 20

# 手工白名单：路径滤子误杀的社区通用名（torch/golang/beautifulsoup 与仓路径无交集但
# 是用户查询真 token；消费侧 token 全等匹配，误伤≈0）。重蒸覆盖写后此表仍生效。
MANUAL = {
    "pytorch": ["torch"],
    "bs4": ["beautifulsoup", "beautifulsoup4"],
    "Pillow": ["pil"],
    "Go": ["golang"],
    "C-Plus-Plus": ["cpp", "stl"],
    "JavaScript": ["js", "ecmascript"],
    "Java": ["jdk", "jvm"],
    "logging-log4j2": ["log4j", "log4shell"],
    "spring-boot": ["spring", "springboot"],
    "spring-security": ["spring"],
    "Chart.js": ["chartjs"],
    "socket.io": ["socketio"],
    "struts": ["struts2"],
}

con = sqlite3.connect(DB)
repos = sorted(r for (r,) in con.execute("SELECT repo FROM repos WHERE done_fts=1"))
comps = set()
for r in repos:
    comps.update(r.lower().split("/"))
print(f"{len(repos)} repos, {len(comps)} path components")


def ask_bonsai(batch):
    lines = "\n".join(f"- {r}" for r in batch)
    body = {
        "messages": [
            {"role": "user", "content": (
                "For each repository below, list 2-5 short aliases/abbreviations a user "
                "might type in a code search query to refer to it (lowercase, single words "
                "or hyphenated words, common community names). "
                "Reply with ONLY a JSON object: {\"repo_name\": [\"alias\", ...]}.\n\n"
                + lines)}],
        "temperature": 0.3, "max_tokens": 1500,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    req = urllib.request.Request("http://127.0.0.1:18087/v1/chat/completions",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    txt = json.loads(urllib.request.urlopen(req, timeout=300).read()) \
        ["choices"][0]["message"]["content"]
    j0, j1 = txt.find("{"), txt.rfind("}")
    return json.loads(txt[j0:j1 + 1]) if j0 >= 0 else {}


table, invalid = {}, 0
t0 = time.time()
for i in range(0, len(repos), BATCH):
    batch = repos[i:i + BATCH]
    try:
        got = ask_bonsai(batch)
    except Exception as e:
        print(f"  batch {i//BATCH}: FAIL {e}")
        continue
    for repo in batch:
        aliases = got.get(repo, [])
        if isinstance(aliases, str):
            aliases = [aliases]
        kept = []
        for a in aliases:
            if not isinstance(a, str):
                continue
            a = a.strip().lower()
            # 幻觉免疫：alias 必须能对上某仓组件（全等或 len>=4 前缀），否则丢弃
            if a and (a in comps or any(c.startswith(a) for c in comps if len(a) >= 4)):
                kept.append(a)
        invalid += len(aliases) - len(kept)
        if kept:
            table[repo] = sorted(set(kept))
    print(f"  batch {i//BATCH + 1}/{(len(repos)+BATCH-1)//BATCH}: "
          f"cum {len(table)} repos, {invalid} dropped", flush=True)

for repo, aliases in MANUAL.items():
    if repo in repos:
        table[repo] = sorted(set(table.get(repo, [])) | set(aliases))

json.dump(table, open(OUT, "w"), indent=1, ensure_ascii=False)
print(f"DONE {len(table)} repos -> {OUT}  ({time.time()-t0:.0f}s, dropped {invalid})")
