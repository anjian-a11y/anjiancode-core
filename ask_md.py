import os, re, sys, json, time, shutil, urllib.request
from zh_en import ZH_EN  # 中→英术语单一表（2026-09-26 收口，原内置表已并入 zh_en.py）

_args = [a for a in sys.argv[1:] if not a.startswith("--")]
USE_EN = "--en" in sys.argv
REBUILD = "--rebuild" in sys.argv
ROOT = _args[1] if len(_args) > 1 else os.path.expanduser("~/lrn/ai/rag")
MODEL = "qwen3.6:35b"
MAX_CHARS = 50000
PER_FILE = 12000
INDEX_CAP = 100000
HERE = os.path.dirname(os.path.abspath(__file__))
_rname = os.path.basename(os.path.normpath(ROOT))
INDEX = os.path.join(HERE, "rag_index.txt" if _rname == "rag" else f"rag_index_{_rname}.txt")
SHM_INDEX = "/dev/shm/" + os.path.basename(INDEX)  # tmpfs 内存盘，读取免磁盘 IO

question = _args[0] if _args else ""

def tokenize(s):
    s = s.lower()
    words = set(re.findall(r"[a-z0-9_\-]{2,}", s))
    cjk = re.sub(r"[^\u4e00-\u9fff]", "", s)
    words |= {cjk[i:i+2] for i in range(len(cjk) - 1)}
    return words

def build_index():
    t0 = time.time()
    n = 0
    with open(INDEX, "w", encoding="utf-8", errors="ignore") as out:
        for dirpath, dirs, names in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules")]
            for name in names:
                if not name.lower().endswith(".md"):
                    continue
                p = os.path.join(dirpath, name)
                try:
                    text = open(p, encoding="utf-8", errors="ignore").read(INDEX_CAP)
                except OSError:
                    continue
                rel = os.path.relpath(p, ROOT).replace("\\", "/")
                out.write(f"\x00{rel}\n{text}")
                n += 1
    print(f"索引重建: {n} 篇, {time.time()-t0:.0f}s -> {INDEX}")

if not os.path.exists(INDEX) or REBUILD:
    build_index()

if not question:
    sys.exit(0)

# --en：让模型先把中文问题翻成英文关键词再检索（更准，多花一次模型调用）
if USE_EN:
    try:
        req = urllib.request.Request("http://localhost:11434/api/chat",
            data=json.dumps({"model": MODEL, "stream": False, "think": False,
                "messages": [{"role": "user", "content": "为安全知识库检索，把下面问题翻译成 8-12 个英文检索关键词（领域术语、工具名、命令名）。只输出逗号分隔的词表，不要解释：\n" + question}]}).encode(),
            headers={"Content-Type": "application/json"})
        kw = json.load(urllib.request.urlopen(req, timeout=300)).get("message", {}).get("content", "")
        print("LLM 关键词扩展: " + kw.strip()[:200])
        question += "\n" + kw
    except Exception as e:
        print("LLM 扩展失败，按原始查询继续: " + str(e))

q_tokens = tokenize(question)
# 中英术语表桥接：CJK bigram 对英文文档全 miss，正则键直接扫查询原文（含"任意文件读取"这类多字词，
# 比 bigram 精确查表覆盖更广）
q_tokens |= {e for pat, en in ZH_EN.items() if re.search(pat, question) for e in en}
if not q_tokens:
    sys.exit("问题太短，无法检索")

t0 = time.time()
if not os.path.exists(SHM_INDEX) and os.path.exists(INDEX):
    shutil.copy(INDEX, SHM_INDEX)
    print(f"索引载入内存盘 {SHM_INDEX}")
raw = open(SHM_INDEX if os.path.exists(SHM_INDEX) else INDEX, encoding="utf-8", errors="ignore").read()
docs = raw.split("\x00")[1:]
print(f"索引 {len(docs)} 篇, 读取 {time.time()-t0:.1f}s")

scored = []
df = {}  # 每个查询词命中的文档数，用于挑区分度最高的主词
for d in docs:
    head_end = d.find("\n")
    rel, text = d[:head_end], d[head_end+1:]
    name_tok = tokenize(os.path.basename(rel))
    path_tok = tokenize(rel)
    score = 0
    for t in q_tokens:
        if t in name_tok:
            score += 4
        elif t in path_tok:
            score += 2
        if t in text:
            score += 1
            df[t] = df.get(t, 0) + 1
    if score:
        scored.append((score, rel, text))
scored.sort(key=lambda x: -x[0])

# 主词保底：区分度最高的查询词（命中文档最少 = 专名，如 mimikatz；credentials 这类泛词 df 高）
# 官方 README 文件名不含专名、布尔分低，但正文满是它——无条件捞进精排池，防泛词文档挤掉
pool = scored[:300]
main = min((t for t in df if t.isascii() and len(t) > 3), key=lambda t: df[t], default=None)
if main:
    for s, r, t in scored[300:]:
        if s > 0 and main in t:
            pool.append((s, r, t))
            if len(pool) >= 400:
                break

# 精排：布尔粗筛不看词频（正文出现 N 次也只算 1 分，长文档吃亏）；
# "has been moved to"/过短 = 内容已迁移的跳转页，只剩链接列表，降权防霸榜；
# 泛词按密度计（每千字符次数）：绝对次数会让超大列表页靠体量霸榜；
# 主词（专名）按绝对次数计分：文档花多少篇幅讲这个实体（README 写 60 次 mimikatz
# 但被几万字稀释，密度信号失真；小文档靠泛词高密度压不住实体文档）
rescored = []
for score, rel, text in pool:
    low = text.lower()
    if "has been moved to" in low or len(text) < 500:
        score //= 4
    else:
        score += sum(min(low.count(t) * 1000 // len(low), 8) for t in q_tokens)
        if main:
            score += min(low.count(main), 30)
    rescored.append((score, rel, text))
rescored.sort(key=lambda x: -x[0])
scored = rescored
print(f"命中 {len(scored)} 篇, 打分 {time.time()-t0:.1f}s\n== 选用文件 ==")

# 选 top5 进上下文：每仓库配额 2 篇防单库霸屏（metasploit 模块文档几百篇同质内容）
repo_n = {}
ctx, used = [], 0
for score, rel, text in scored:
    if used >= MAX_CHARS:
        break
    repo = rel.split("/")[0]
    if repo_n.get(repo, 0) >= 2:
        continue
    repo_n[repo] = repo_n.get(repo, 0) + 1
    text = text[:PER_FILE]
    if used + len(text) > MAX_CHARS:
        text = text[: MAX_CHARS - used]
    ctx.append(f"### 文件: {rel}\n\n{text}")
    used += len(text)
    print(f"  {rel}  (score={score}, {len(text)}字符)")
    if len(ctx) >= 5:
        break

print(f"\n== 共载入 {used} 字符, 检索耗时 {time.time()-t0:.1f}s ==\n")

payload = {
    "model": MODEL,
    "messages": [
        {"role": "system", "content": "根据提供的文档回答问题。用简体中文。命令和参数必须逐字来自文档，文档里没有的命令一律不许写。不确定就说不知道。\n\n" + "\n\n".join(ctx)},
        {"role": "user", "content": question},
    ],
    "stream": True,
    "think": False, # qwen3.6 是 thinking 模型，关掉思考直接出答案（/v1 接口会把正文扔进 reasoning 字段导致 0 输出）
}
req = urllib.request.Request(
    "http://localhost:11434/api/chat",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
t1 = time.time()
tok = 0
with urllib.request.urlopen(req, timeout=600) as r:
    for line in r:
        line = line.strip()
        if not line:
            continue
        c = json.loads(line).get("message", {}).get("content", "")
        if c:
            tok += len(c)
            sys.stdout.write(c)
            sys.stdout.flush()
print(f"\n\n== {tok} 字, {time.time()-t1:.1f}s ==")
