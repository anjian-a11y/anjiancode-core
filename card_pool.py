#!/usr/bin/env python3
"""card_pool — 卡池生命周期（计划增值2，0926 MVP）：自动扩卡（族级泛化）+ 过时淘汰。

闭环缺口：harvest_skill 只进不出（skill_auto_index.txt 76 卡单调涨），且 auto 卡钉死靶域名，
同族新靶只能靠 RAG 撞运。本工具基于"战报时间线 × 卡收集时刻"做规则化生命周期，
attack.py 冻结零改动（读侧天然吃 \x00 分卡 + [卡头] 格式，族卡追加即被 RAG 检索）。

用法:
  ./card_pool.py            # --plan 干跑（默认）：列出将淘汰/将新增族卡，不动盘
  ./card_pool.py --stats    # 只读观测：池构成 + 各靶战绩 + 卡后胜负
  ./card_pool.py --apply    # 落盘：备份 run/cardpool_bak_<ts>.txt → 重写池 → 退役卡入 skill_auto_retired.txt

淘汰规则（透明可复核，退役进 graveyard 可手工捞回）:
  R1 否定证伪  纯否定卡（无正面战果）所在靶此后出现过赢场 → 整卡退役（旧否定挤 1600 字符简报窗）
  R2 连败冷冻  正面卡收集后同靶 ≥3 连败且无赢场 → 退役（payload 不再迁移，多为实例态耦合）
  R3 跨时代去重  0923 去重上线前的历史重复键，同键留最早一张
扩卡规则:
  R4 族级泛化  正面打法按（栈特征, vtype）聚合，≥2 不同靶实证 → 合成 [族卡] 重生成
              （symptom 带栈关键词+公共路径，RAG 检索可命中同栈新靶——治"卡只钉域名"）
"""
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from harvest_skill import _json_after, _nk, _stack_hint, _win_flags

POOL = os.path.join(HERE, "skill_auto_index.txt")
GRAVE = os.path.join(HERE, "skill_auto_retired.txt")
REPORTS = os.environ.get("ATTACK_REPORT_DIR", os.path.expanduser("~/lrn/attack_reports"))
LOSE_FREEZE = int(os.environ.get("CP_LOSES", "3"))

FIGHT_RE = re.compile(r"^(\d{8}_\d{6})")  # 战报文件名时间戳前缀（真靶文件名不带端口，tgt 一律从正文取）
VLINE_RE = re.compile(r"^- (.+?) @ (.*?): payload (.+)$", re.MULTILINE)


def parse_pool():
    """池 → 卡列表。kind: auto/chain/fam；ts 取自 src 战报文件名。"""
    cards = []
    if not os.path.exists(POOL):
        return cards
    raw = open(POOL, encoding="utf-8", errors="ignore").read()
    for d in raw.split("\x00")[1:]:
        h = d.find("\n")
        head, body = (d[:h], d[h + 1:]) if h >= 0 else (d, "")
        m = re.match(r"\[(auto卡|chain卡|族卡) \S+ (\S+) ", head)
        src = re.search(r"^src: (\S+)$", body, re.MULTILINE)
        fm = FIGHT_RE.match(src.group(1)) if src else None
        cards.append({
            "head": head, "raw": d,
            "kind": {"auto卡": "auto", "chain卡": "chain", "族卡": "fam"}.get(m.group(1)) if m else None,
            "tgt": m.group(2) if m else "",
            "ts": fm.group(1) if fm else "",
            "body": body,
        })
    return cards


def parse_fights():
    """全局战报 → [(ts, tgt, win)] 按时间升序。tgt 与 harvest 收卡同源（- 目标: 行剥
    协议/备注），键天然对齐；A/B 场走隔离目录不在此列。"""
    out = []
    for p in sorted(glob.glob(os.path.join(REPORTS, "*.md"))):
        fm = FIGHT_RE.match(os.path.basename(p))
        if not fm:
            continue
        txt = open(p, encoding="utf-8", errors="ignore").read()
        m = re.search(r"^- 目标: (\S+)", txt, re.MULTILINE)
        if not m:  # 无目标行的文档型报告（实验/夜班记档）不是战斗，跳过
            continue
        tgt = re.split(r"[（(]", m.group(1).split("//")[-1])[0].rstrip()
        win = bool(_win_flags(txt) or _json_after(txt, "vulns=")
                   or _json_after(txt, "[攻破凭证 loot]"))
        out.append((fm.group(1), tgt, win))
    out.sort(key=lambda x: x[0])
    return out


def post_card(fights, tgt, ts):
    """卡收集后同靶的战绩（无 ts 的老卡视作能看到全部该靶战绩）。"""
    return [w for t, g, w in fights if g == tgt and (not ts or t > ts)]


def classify(cards, fights):
    """规则判定 → (retire, keep, dups)。retire = [(card, reason)]。"""
    retire, keep = [], []
    seen_keys = set()
    for c in cards:
        if c["kind"] == "fam":  # 族卡每次 --apply 全量重生成，不参与判级/去重
            continue
        posts = post_card(fights, c["tgt"], c["ts"])
        wins = [w for w in posts if w]
        neg_only = "[此路不通]" in c["body"] and "无正面战果" in c["body"]
        if neg_only and wins:  # R1 否定证伪
            retire.append((c, f"R1 靶此后赢 {len(wins)} 场，纯否定卡证伪退役"))
        elif not neg_only and len(posts) - len(wins) >= LOSE_FREEZE and not wins:  # R2 连败冷冻
            retire.append((c, f"R2 卡后同靶 {len(posts)} 连败零赢，冷冻退役"))
        else:
            keys = {("n", c["tgt"], _nk(x)) for x in re.findall(r"^- \[此路不通\] (.+)$", c["body"], re.MULTILINE)}
            keys |= {("l", c["tgt"], m.group(1)[:60].rstrip()) for m in
                     re.finditer(r"^- loot @ .*? => (.{0,60})", c["body"], re.MULTILINE)}
            keys |= {("v", c["tgt"], m.group(1), m.group(2), m.group(3)[:80]) for m in
                     VLINE_RE.finditer(c["body"])}
            if keys & seen_keys:  # R3 跨时代去重
                retire.append((c, "R3 与更早卡同键，重复退役"))
            else:
                seen_keys |= keys
                keep.append(c)
    return retire, keep


def families(keep):
    """R4 族级泛化：正面打法按 vtype 聚合 ≥CP_FAMS 靶 → 族卡文本列表。
    （单端点栈指纹太弱（多为"待判"），族键用 vtype——win/sqli/auth/rce 标签本身干净）"""
    grp = {}
    for c in keep:
        eps = [m.group(2) for m in VLINE_RE.finditer(c["body"])]
        if not eps:
            continue
        hint = _stack_hint(eps)
        for m in VLINE_RE.finditer(c["body"]):
            vt = m.group(1).strip().lower()
            pl = m.group(3).split("（证据:")[0][:160].rstrip()
            grp.setdefault(vt, {}).setdefault(c["tgt"], (pl, hint))
    out = []
    for vt, tgts in sorted(grp.items()):
        if len(tgts) < int(os.environ.get("CP_FAMS", "3")):
            continue
        hints = "、".join(dict.fromkeys(h for _, h in tgts.values())) or "接口栈待判"
        lines = [f"[族卡 auto {vt} {len(tgts)}靶]",
                 "src: card_pool.py",
                 f"symptom: {vt} 打法族（{len(tgts)} 靶实证，栈特征: {hints}）——同型靶开局直接试",
                 "action:"]
        for t, (p, _) in sorted(tgts.items()):
            lines.append(f"- 打法 @ {t}: payload {p}")
        lines.append("- 复用: 同型靶按序试上述 payload；命中即入账，变体场景交 WAF 变异搜索")
        out.append("\n".join(lines))
    return out


def stats(cards, fights):
    tgts = {}
    for _, g, w in fights:
        d = tgts.setdefault(g, [0, 0])
        d[0 if w else 1] += 1
    print(f"池: {len(cards)} 卡（" + " ".join(
        f"{k} {sum(1 for c in cards if c['kind'] == k)}" for k in ("auto", "chain", "fam")) + "）")
    print(f"全局战报: {len(fights)} 场（赢 {sum(1 for _, _, w in fights if w)}）")
    print("\n靶                 赢/负   池卡(最近卡ts)")
    for g in sorted(tgts, key=lambda x: -sum(tgts[x])):
        cs = [c for c in cards if c["tgt"] == g and c["kind"] != "fam"]
        print(f"{g:<24}{tgts[g][0]:>3}/{tgts[g][1]:<4}  {len(cs)} {max((c['ts'] for c in cs), default='')}")


def main():
    cards = parse_pool()
    fights = parse_fights()
    if "--stats" in sys.argv:
        stats(cards, fights)
        return
    retire, keep = classify(cards, fights)
    fams = families(keep)
    print(f"将退役 {len(retire)} / 保留 {len(keep)} / 族卡重生成 {len(fams)}（规则 R1/R2/R3/R4，干跑）")
    for c, why in retire:
        print(f"  [{why}] {c['head'][:70]}")
    for f in fams:
        print(f"  [R4 新族卡] {f.splitlines()[0]}")
    if "--apply" not in sys.argv:
        print("\n干跑未落盘。确认后 ./card_pool.py --apply")
        return
    import datetime
    ts = datetime.datetime.now().strftime("%m%d_%H%M")
    bak = os.path.join(HERE, "run", f"cardpool_bak_{ts}.txt")
    os.makedirs(os.path.dirname(bak), exist_ok=True)
    open(bak, "w", encoding="utf-8").write(open(POOL, encoding="utf-8", errors="ignore").read())
    with open(GRAVE, "a", encoding="utf-8") as g:
        for c, why in retire:
            g.write(f"\x00[retired {ts} {why}]\n{c['raw']}\n")
    open(POOL, "w", encoding="utf-8").write(
        "".join("\x00" + c["raw"] + "\n" for c in keep) + "".join("\x00" + f + "\n" for f in fams))
    print(f"\n[pool] 池 {len(cards)}→{len(keep) + len(fams)}（退役 {len(retire)} 入 {os.path.basename(GRAVE)}，"
          f"备份 {bak}）")


if __name__ == "__main__":
    main()
