#!/usr/bin/env python3
"""场间预算门（增值4 三粒度的场间层）：按靶的历史战绩定新场预算档位。

轮内（ATTACK_ROUND_CAP）/ 场内（S5 三重预算）已在 attack.py；本件补场间——
run.sh 发射时 ROUND/BUDGET 原来全局写死 55/1400，不看战绩：52L 钉子户与
盲打新靶同预算。一表三档（parse_fights 战绩口径与卡池/曲线同源）：

  new    无战绩          → 不干预（stdout 空，run.sh 默认 55/1400 全预算盲打）
  proven 赢过 ≥1 场      → ROUND=40 BUDGET=1000（已证可破+卡池图谱在手，收复省预算）
  stuck  零赢且败 ≥5 场  → ROUND=30 BUDGET=800 + stderr 提示（不拒发，人裁决是否继续）

stdout 只出赋值行（run.sh eval 消费），原因走 stderr 直显终端。
用户显式给 ROUND/BUDGET 时 run.sh 侧已绕过本门（显式覆盖优先）。
"""
import os
import sys

from card_pool import parse_fights

STUCK = int(os.environ.get("BG_STUCK", "5"))
TIERS = {"proven": ("40", "1000"), "stuck": ("30", "800")}


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    key = sys.argv[1].split("//")[-1].split("/")[0].rstrip()  # netloc 带端口，与 parse_fights tgt 同形
    hist = [(ts, win) for ts, tgt, win in parse_fights() if tgt == key]
    w = sum(1 for _, win in hist if win)
    l = len(hist) - w
    if not hist:
        print(f"[gate] {key} 新靶盲打，全预算 55/1400（不干预）", file=sys.stderr)
        return
    if w == 0 and l >= STUCK:
        tier = "stuck"
        msg = f"{key} 钉子户 {l}L 零赢——降档 30/800；换卡/换打法或显式 ROUND=/BUDGET= 全预算"
    elif w >= 1:
        tier = "proven"
        msg = f"{key} {w}W{l}L 已证可破——收复档 40/1000"
    else:
        print(f"[gate] {key} {l}L 零赢未到冷却线({STUCK})，全预算 55/1400（不干预）", file=sys.stderr)
        return
    r, b = TIERS[tier]
    print(f"ROUND={r} BUDGET={b}")
    print(f"[gate] {msg}", file=sys.stderr)


if __name__ == "__main__":
    main()
