#!/usr/bin/env python3
import os
"""all17 战场复盘盘点（只读）：编排时间线/每兵轮次与工具分布/账本/链态/信箱 → 摘要落盘。
蒸馏输入件，不碰战场不拉 api。"""
import glob, json, os, re, collections

RUN = os.path.expanduser("~/lrn/ai/run")
SW = f"{RUN}/swarm_all17_example_com"
TG = "all17_example_com_#_ai-tab7"
SLOTS = ["recon", "recon2", "web", "deep", "exploit", "api"]
OUT = [f"== all17 联动复盘盘点 {TG} =="]

# 1) 在役时间线：分时日志（重启史）+ launch log 的 resume 行
tls = sorted(glob.glob(f"{RUN}/api_*_{TG}_*.log"))
OUT.append(f"\n[1] 单兵会话史（分时日志 {len(tls)} 个）:")
by = collections.defaultdict(list)
for f in tls:
    m = re.match(rf"api_(\w+)_{TG}_(\d{{4}}_\d{{4}})\.log", os.path.basename(f))
    if m: by[m.group(1)].append(m.group(2))
for s in sorted(by): OUT.append(f"  {s:9s} {len(by[s])} 段: {' '.join(by[s])}")

# 2) 每兵：轮次/工具分布/续跑点（launch log）
OUT.append("\n[2] 每兵作战统计（launch log）:")
for s in SLOTS:
    p = f"{SW}/{s}.launch.log"
    if not os.path.exists(p): continue
    rounds, tools, resumes = set(), collections.Counter(), []
    for ln in open(p, encoding="utf-8", errors="ignore"):
        m = re.match(r"\[r(\d+)", ln)
        if m: rounds.add(int(m.group(1))); continue
        m = re.match(r"  \[(\w+)\]", ln)
        if m: tools[m.group(1)] += 1; continue
        m = re.search(r"\[resume\] 回灌.*从 r(\d+) 续跑", ln)
        if m: resumes.append(int(m.group(1)))
    span = f"r{min(rounds)}-r{max(rounds)}" if rounds else "-"
    OUT.append(f"  {s:9s} 轮次 {span}（续跑点 {resumes}）| 调用 top: {tools.most_common(8)}")

# 3) 账本：vulns + loot（在役断点）
OUT.append("\n[3] 战果账本（在役断点 vulns/loot）:")
tot = collections.Counter()
for s in SLOTS:
    p = f"{RUN}/sess_api_{s}_{TG}.json"
    if not os.path.exists(p): continue
    d = json.load(open(p))
    vs = d.get("vulns") or []
    if isinstance(vs, dict): vs = [dict(v, type=k[0], endpoint=k[1]) for k, v in vs.items()]
    lo = d.get("loot") or []
    for v in vs:
        g = v.get("grade", "P?"); tot[g] += 1
        OUT.append(f"  [{s}] {g} {v.get('type')} @ {(v.get('endpoint') or '').replace('https://','')[:60]} | ev: {(v.get('evidence') or '')[:80]}")
    if lo: OUT.append(f"  [{s}] loot×{len(lo)}: {[x.get('source','')[:50] for x in lo[:6]]}")
OUT.append(f"  合计 {sum(tot.values())} 项，分级分布 {dict(tot)}")

# 4) 链态
OUT.append("\n[4] 链态:")
for s in SLOTS:
    p = f"{RUN}/sess_api_{s}_{TG}.json"
    if not os.path.exists(p): continue
    d = json.load(open(p))
    cw, cp, ch = d.get("chain_won") or [], d.get("chain_park") or [], d.get("chain") or {}
    if cw or cp or ch:
        OUT.append(f"  [{s}] won={json.dumps(cw, ensure_ascii=False)[:200]} park={json.dumps(cp, ensure_ascii=False)[:150]} chain={json.dumps(ch, ensure_ascii=False)[:200]}")
bb = [json.loads(l) for l in open(f"{SW}/blackboard.jsonl", encoding="utf-8", errors="ignore") if l.strip()]
OUT.append(f"  blackboard.jsonl {len(bb)} tick；chains.json won/live 见上；graph tok 账见盘点前")

# 5) 信箱
mb = sorted(glob.glob(f"{SW}/mailbox/*"))
OUT.append(f"\n[5] 信箱指令 {len(mb)} 个:")
for f in mb:
    lines = [l for l in open(f, encoding="utf-8", errors="ignore") if l.strip()]
    OUT.append(f"  {os.path.basename(f)}: {len(lines)} 条；首条 {lines[0][:120] if lines else ''}")

txt = "\n".join(OUT)
open(f"{RUN}/distill_all17_summary.txt", "w", encoding="utf-8").write(txt)
print(txt[:9000])
print(f"\n... 落盘 {RUN}/distill_all17_summary.txt ({len(txt)} chars)")
