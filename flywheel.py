#!/usr/bin/env python3
"""数据飞轮聚合器（计划第五节第 5 件收口，0926）：跨场死因→行为矫正卡 + bench→弱卡修复清单。

第 6 期已落单场闭环（launch 战果卡/deaths 单场注入/harvest 战报回灌）；本件补跨场聚合：
打仗→收卡→下场更强的最后一环——同一死因多场复现说明不是运气是行为缺陷，产矫正卡回灌；
bench miss 靶是卡册弱判据的实锤线索，聚合打印供修卡。
用法: ./flywheel.py          （全跑：deaths 矫正卡回灌 + bench 修复清单）
      ./flywheel.py deaths   （只跑死因聚合）
      ./flywheel.py bench    （只跑 bench 聚合）
"""
import glob
import json
import sys
from collections import Counter
from datetime import datetime, timedelta

HERE = "."
IDX = "skill_auto_index.txt"
WIN_DAYS = 7
# (title, phase) → 矫正策略；None=任意相位兜底。新死因进表一行即收敛。
FIX = {
    ("轮次耗尽", "recon"): "开局别裸探：先盘点 preflight 注卡/autoshot 战果卡实锤面，只打残差；同面三轮负即换向",
    ("轮次耗尽", None): "轮次稀缺：实锤即升级（读旗/写马/横向），勿在疑似面反复确认同一判据",
    ("预算耗尽", None): "单链预算管控：连续 2 轮全负止损换面；submit_vuln 及时入账防重打烧预算",
}


def load_deaths():
    out = []
    for f in glob.glob(f"{HERE}/run/deaths_*.jsonl"):
        for line in open(f, encoding="utf-8", errors="ignore"):
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            out.append(d)
    return out


def deaths_cards():
    """近 WIN_DAYS 天窗聚合：同一 (title, phase) ≥3 场 → 矫正卡（时间窗防一张卡永驻）。"""
    cut = datetime.now() - timedelta(days=WIN_DAYS)
    cnt = Counter()
    for d in load_deaths():
        try:
            ts = datetime.strptime(d.get("ts", ""), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if ts >= cut:
            cnt[(d.get("title"), d.get("phase"))] += 1
    cards = []
    for (title, phase), n in sorted(cnt.items(), key=lambda x: -x[1]):
        if n < 3:
            continue
        fix = FIX.get((title, phase)) or FIX.get((title, None))
        if not fix:
            continue
        tag = f"矫正卡·死因聚合 {title}" + (f"@{phase}" if phase else "")
        cards.append(f"[{tag} 近{WIN_DAYS}天{n}场同因]\nsrc: flywheel deaths 聚合\n"
                     f"action: {fix}。此为多场复现行为缺陷，非单场运气。")
    return cards


def write_idx(new_cards, tag_prefix):
    """回灌 skill_auto_index：同 tag 旧卡清换防堆积（\x00 分隔协议与 launch.sh 一致）。"""
    if not new_cards:
        return 0
    raw = open(IDX, encoding="utf-8", errors="ignore").read()
    keep = [p for p in raw.split("\x00") if p and not p[1:].startswith(tag_prefix) and tag_prefix not in p[:60]]
    with open(IDX, "w", encoding="utf-8") as f:
        f.write("\x00".join(keep + new_cards) + "\x00")
    return len(new_cards)


def bench_report():
    """全 bench_*.json 按靶合并（同 env 取最新一次）→ 实锤率 + miss 靶修复清单。

    单看"最新一份"会被只跑几靶的增量跑分骗（0926 扩集跑 4 靶即覆盖了 17 靶全量口径），
    故按 env 归并历史再统计。"""
    files = sorted(glob.glob(f"{HERE}/run/bench_*.json"))
    if not files:
        print("[flywheel] 无 bench 记录")
        return
    merged = {}
    for f in files:  # 时间序覆盖：后跑的靶记录盖前面的
        try:
            d = json.load(open(f))
        except json.JSONDecodeError:
            continue
        for b in d.get("benches", []):
            if b.get("env") and "hit" in b:
                merged[b["env"]] = b
    rows = list(merged.values())
    if not rows:
        print("[flywheel] bench 记录无有效记分行")
        return
    miss = [b for b in rows if not b.get("hit")]
    kill = sum(1 for b in rows if str(b.get("verdict", "")).startswith("实锤"))
    print(f"[flywheel] bench 归并 {len(files)} 份 / {len(rows)} 靶: 命中 {len(rows)-len(miss)} 实锤 {kill}")
    for b in miss:
        print(f"  [修靶] {b['env']} 期望 {b['want']} verdict={b.get('verdict', '')[:60]}"
              f" → 查 playbook 该卡 fingerprint/判据是否过窄")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode in ("deaths", "all"):
        n = write_idx(deaths_cards(), "矫正卡·死因聚合")
        print(f"[flywheel] deaths 聚合: 回灌 {n} 张矫正卡")
    if mode in ("bench", "all"):
        bench_report()


if __name__ == "__main__":
    main()
