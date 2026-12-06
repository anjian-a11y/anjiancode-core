#!/usr/bin/env python3
"""链态驱动 RAG 推送 watcher（计划926 六·3）：拉改推。

盯 run/sess_*.json 的黑板 "bb".chain 域新跃迁 → 用 attack.py search_docs 同源
三层索引（skill_index 血战卡 2.5 / skill_auto_index 自动收卡 2.0 / cyber_index
方法论 0.0）轻量 BM25 检索该链打法 → 提炼 ≤300 chars 卡片落
run/rag_push/<链名>.txt → 黑板 tick 附加进快照（blackboard snapshot 消费端已就位）。

打法知识自动跟上链态，不等模型想起查——watcher 没跟上黑板兜底给查询令（模型
自己 search_docs），两边都通。纯本地索引扫描零模型调用，不占 server slot，
无需战场互斥。
"""
import glob
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PUSH = os.path.join(HERE, "run", "rag_push")
STATE = os.path.join(PUSH, ".state.json")  # 链名 -> rank（升即新跃迁）
sys.path.insert(0, HERE)
from blackboard import _RAG_Q, _ST_RANK  # 查询词表/态序与黑板单份同源

# 三层索引与 attack.py _load 同源同 bonus（\x00 分隔，头行 rel 正文 rest）
_LAYERS = [
    (os.path.join(HERE, "skill_index.txt"), 2.5),
    (os.path.join(HERE, "skill_auto_index.txt"), 2.0),
    (os.path.join(HERE, "cyber_index.txt"), 0.0),
]
_docs = None
_docs_sig = None


def _load_idx():
    """守护长驻跨多场：harvest/flywheel/prescan 场间在写索引——mtime 变即重载，
    否则第二场起回灌的新卡永远搜不到（attack.py 每场新进程无此问题，守护件独有）。"""
    global _docs, _docs_sig
    sig = tuple((os.path.getmtime(p) if os.path.exists(p) else 0.0) for p, _ in _LAYERS)
    if _docs is not None and sig == _docs_sig:
        return _docs
    docs = []
    for path, bonus in _LAYERS:
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="ignore") as f:
                raw = f.read()
        for d in raw.split("\x00")[1:]:
            h = d.find("\n")
            if h < 0:
                h = len(d)
            docs.append((d[:h], d[h + 1:], bonus))
    _docs, _docs_sig = docs, sig
    return docs


def _tok(s):
    s = s.lower().replace("-", " ").replace(".", " ")
    w = set(re.findall(r"[a-z0-9_]{2,}", s))
    c = re.sub(r"[^\u4e00-\u9fff]", "", s)
    return w | {c[i:i + 2] for i in range(len(c) - 1)}


def search(q, topn=2):
    """attack.py search_docs 轻量版：路径级命中 4/2 + 正文频次封顶 4 + 层 bonus。"""
    qt = _tok(q)
    hits = []
    for rel, text, bonus in _load_idx():
        bt, rt = _tok(os.path.basename(rel)), _tok(rel)
        s = 0
        for t in qt:
            if t in bt:
                s += 4
            elif t in rt:
                s += 2
            s += min(text[:8000].count(t), 4)
        if s:
            hits.append((s + bonus * 2, rel, text))
    hits.sort(key=lambda x: -x[0])
    return hits[:topn]


def make_card(q):
    """top2 卡各取标题+正文精华行，拼 ≤300 chars 打法卡。"""
    out = []
    for _, rel, text in search(q):
        body = re.sub(r"\s+", " ", text[:1200]).strip()[:140]
        out.append(f"{os.path.basename(rel)}: {body}")
    return " ┃ ".join(out)[:300] if out else ""


def scan():
    """一轮：读全部 sess 的 chain 域，rank 升的 _RAG_Q 链 → 检索落卡。返回本轮动作数。"""
    state = {}
    if os.path.exists(STATE):
        try:
            with open(STATE, encoding="utf-8") as f:
                state = json.load(f)
        except ValueError:
            pass  # 半文件（写入中断）：丢 rank 基线重来，最坏重推一张卡
    # 多战场并发：链 rank 取各 sess 最大值（卡片全局单文件，同链打法本就同质）
    now = {}
    for sp in glob.glob(os.path.join(HERE, "run", "sess_*.json")):
        try:
            with open(sp, encoding="utf-8") as f:
                bb = json.load(f).get("bb") or {}
        except (OSError, ValueError):
            continue
        for k, v in (bb.get("chain") or {}).items():
            if isinstance(v, list) and v:
                r = _ST_RANK.get(v[0], 0)
                now[k] = max(now.get(k, -2), r)
    os.makedirs(PUSH, exist_ok=True)
    n = 0
    for k, r in now.items():
        if k not in _RAG_Q or state.get(k, -2) >= r:
            continue
        card = make_card(_RAG_Q[k])
        if card:
            with open(os.path.join(PUSH, f"{k}.txt"), "w", encoding="utf-8") as f:
                f.write(card)
            n += 1
            print(f"[rag_push] {k} 跃迁(rank {state.get(k, -2)}→{r}) → 打法卡 {len(card)} chars", flush=True)
        state[k] = r
    for k in list(state):
        if k not in now:  # 靶场重置换靶：旧链态清场
            del state[k]
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, STATE)  # 原子写：写入中断不留半文件（与 attack.py _atomic_json 同法）
    return n


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        # 冒烟：假跃迁状态 → 检索落卡 → 黑板消费端闭环（不碰真 .state）
        os.makedirs(PUSH, exist_ok=True)
        assert search(_RAG_Q["ssti"]), "三层索引至少一卡命中 ssti 查询"
        card = make_card(_RAG_Q["ssti"])
        assert 0 < len(card) <= 300, card
        with open(os.path.join(PUSH, "ssti.txt"), "w", encoding="utf-8") as f:
            f.write(card)
        from blackboard import CONFIRMED, Blackboard
        bb = Blackboard()
        bb._chain_set("ssti", CONFIRMED, "smoke")
        s = bb.tick(3)  # dirty 跃迁 + 距上次≥3 → 拍
        assert "打法卡" in s and "ssti" in s, s
        os.remove(os.path.join(PUSH, "ssti.txt"))
        # mtime 失效重载：守护长驻跨场，索引被 harvest/flywheel 改后必须搜得到新卡
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tf:
            tf.write("\x00newcard.md\nfreshmetric payload zz9x7q")
            tp = tf.name
        import rag_push as _rp  # __main__ 下再 import 一份干净实例（顶层零 IO 无副作用）
        _real = _rp._LAYERS
        _rp._LAYERS, _rp._docs, _rp._docs_sig = [(tp, 0.0)], None, None
        assert len(_rp.search("freshmetric")) == 1 and "zz9x7q" in _rp.search("freshmetric")[0][2]
        with open(tp, "a", encoding="utf-8") as f:  # 追加新卡 + mtime 变
            f.write("\x00card2.md\nsecondcard qq8w2e")
        os.utime(tp, (time.time() + 2, time.time() + 2))
        assert len(_rp.search("secondcard")) == 1 and "qq8w2e" in _rp.search("secondcard")[0][2]
        _rp._LAYERS, _rp._docs, _rp._docs_sig = _real, None, None  # 还原
        os.unlink(tp)
        print("rag_push smoke OK:", len(card), "chars")
        sys.exit(0)
    if "--once" in sys.argv:
        print(f"[rag_push] 单轮扫描：{scan()} 张卡动作")
        sys.exit(0)
    interval = 30
    for i, a in enumerate(sys.argv):
        if a == "--interval" and i + 1 < len(sys.argv):
            interval = int(sys.argv[i + 1])
    print(f"[rag_push] 守护启动：盯 run/sess_*.json 链态，每 {interval}s 一轮", flush=True)
    while True:
        try:
            scan()
        except Exception as e:  # noqa: BLE001 —— 常驻守护：单轮异常不陪葬（fail_watch 同款）
            print(f"[rag_push] 单轮异常（继续值守）：{e}", flush=True)
        time.sleep(interval)
