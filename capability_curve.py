#!/usr/bin/env python3
"""跨场能力曲线（增值3）：全局战报时间线 → 跨场能力度量。

口径与 card_pool.parse_fights 同源（ts/tgt/win 直接复用），本件补轮数/耗时
成本维度。产出三块：
  1) 分桶曲线：全场/首战(泛化)/复战(继承) 三线胜率随时间
  2) 到破成本：赢场轮数中位数（首战 vs 复战）
  3) 能力分单行（v5 机器自搜的 fitness 信号，--json 机器可读）
A/B 场走隔离目录不在此列，曲线只反映产线战斗。
"""
import glob
import json
import os
import re
import sys

from card_pool import REPORTS, parse_fights

ROUND_RE = re.compile(r"^- 轮数: (\d+) \| 耗时: (\d+)s", re.MULTILINE)


def cost_by_ts():
    """{ts: (rounds, dur)}——战报头"- 轮数: N | 耗时: Xs"，缺行不计。"""
    out = {}
    for p in glob.glob(os.path.join(REPORTS, "*.md")):
        fm = re.match(r"(\d{8}_\d{6})", os.path.basename(p))
        if not fm:
            continue
        m = ROUND_RE.search(open(p, encoding="utf-8", errors="ignore").read())
        if m:
            out[fm.group(1)] = (int(m.group(1)), int(m.group(2)))
    return out


def median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def pct(w, n):
    return f"{100 * w / n:.0f}%" if n else "--"


def rate_line(recs):
    """(win, n, 首战win, 首战n, 复战win, 复战n) 一次扫过。"""
    w = fw = rw = fn = rn = 0
    for r in recs:
        w += r["win"]
        if r["first"]:
            fw += r["win"]
            fn += 1
        else:
            rw += r["win"]
            rn += 1
    return w, len(recs), fw, fn, rw, rn


def main():
    show_json = "--json" in sys.argv
    cost = cost_by_ts()
    seen = set()
    recs = []
    for ts, tgt, win in parse_fights():
        first = tgt not in seen  # 首战=该靶历史首场，泛化信号；复战=继承信号
        seen.add(tgt)
        recs.append({"ts": ts, "tgt": tgt, "win": win, "first": first,
                     "r": cost.get(ts, (None, None))[0]})

    w, n, fw, fn, rw, rn = rate_line(recs)
    win_rounds = [r["r"] for r in recs if r["win"] and r["r"]]
    fwr = [r["r"] for r in recs if r["win"] and r["first"] and r["r"]]
    rwr = [r["r"] for r in recs if r["win"] and not r["first"] and r["r"]]
    win_durs = [cost[r["ts"]][1] for r in recs if r["win"] and r["ts"] in cost]

    # 滑动近窗（CAP_WINDOW 场）
    W = int(os.environ.get("CAP_WINDOW", "30"))
    tail = recs[-W:]
    tw, tn, tfw, tfn, _, _ = rate_line(tail)

    # 分桶曲线（CAP_BUCKETS 桶等量切）
    B = int(os.environ.get("CAP_BUCKETS", "12"))
    step = max(1, (n + B - 1) // B)
    buckets = [recs[i:i + step] for i in range(0, n, step)]

    m = {
        "fights": n, "targets": len(seen), "win": w / n if n else 0,
        "blind": fw / fn if fn else None, "blind_n": fn,
        "repeat": rw / rn if rn else None, "repeat_n": rn,
        "med_win_rounds": median(win_rounds),
        "med_win_rounds_blind": median(fwr),
        "med_win_rounds_repeat": median(rwr),
        "med_win_dur_s": median(win_durs),
        "recent_win": tw / tn if tn else None,
        "recent_blind": tfw / tfn if tfn else None,
        "window": W,
    }
    if show_json:
        print(json.dumps(m, ensure_ascii=False))
        return

    def f(x):
        return f"{100 * x:.0f}%" if x is not None else "--"

    print(f"跨场能力曲线  靶 {len(seen)} 场 {n}  (首战 {fn} / 复战 {rn})")
    print(f"全史胜率 {f(m['win'])}   首战 {f(m['blind'])}   复战 {f(m['repeat'])}")
    print(f"近{W}场  胜率 {f(m['recent_win'])}   首战 {f(m['recent_blind'])}")
    print(f"到破轮数中位  全赢 {m['med_win_rounds']}  首战赢 {m['med_win_rounds_blind']}"
          f"  复战赢 {m['med_win_rounds_repeat']}   赢场耗时中位 {m['med_win_dur_s']}s")
    print()
    print("段   时间             场  全场    首战    复战   赢轮中位")
    for i, bk in enumerate(buckets, 1):
        bw, bn, bfw, bfn, brw, brn = rate_line(bk)
        brs = median([r["r"] for r in bk if r["win"] and r["r"]])
        bar = "█" * round(100 * bw / bn / 5) if bn else ""
        brs = "--" if brs is None else brs
        print(f"{i:02d}  {bk[0]['ts'][:8]}~{bk[-1]['ts'][:8]}  {bn:3d} "
              f"{pct(bw, bn):>5}{bar:<21s} {pct(bfw, bfn):>5}  {pct(brw, brn):>5}   {brs}")
    print()
    print("capability v1: " + json.dumps(m, ensure_ascii=False))


if __name__ == "__main__":
    main()
