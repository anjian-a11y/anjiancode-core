#!/usr/bin/env python3
"""判官岗 DPO 数据流水线（计划第五节第 7 件，0926）：sess_*.json 滑窗导出僵死/换向标注对。

判官任务：给定近 K 轮战场窗口 → 判断当前方向僵死该换向 / 有效该继续。
标注来源（零人工）：窗口后未来 3 轮的实际结局——
  同骨架连续负且换向后得正 → chosen=换向 rejected=继续
  窗口内已 hit → chosen=继续（同面升级）rejected=换向
用法: ./export_dpo.py [run/sess_*.json ...] > run/dpo_judge.jsonl   （缺省全档）
"""
import glob
import json
import re
import sys

WIN = 6          # 判官窗：最近 K 条（assistant 意图+tool 结果对）
FUT = 3          # 未来 N 轮验证标签
HIT = re.compile(r"(?i)\bhit\b|实锤|\[ACCEPTED\]|flag\{|uid=\d+|root:x|connection established")


def skel(m):
    """assistant 工具调用的骨架名（tool:call → 'name(action)'）。"""
    t = m.get("tool_calls") or []
    if not t:
        return None
    f = t[0].get("function") or {}
    try:
        args = json.loads(f.get("arguments") or "{}")
    except json.JSONDecodeError:
        args = {}
    act = args.get("action") or args.get("cmd") or ""
    return f"{f.get('name')}({str(act)[:24]})"


def brief(m):
    """窗内消息摘要：意图行或结果头 300 字符。"""
    if m.get("role") == "tool":
        return "结果: " + str(m.get("content") or "")[:300]
    s = skel(m)
    return f"意图: {s}" if s else str(m.get("content") or "")[:300]


def export(f):
    try:
        d = json.load(open(f))
    except (json.JSONDecodeError, OSError):
        return
    ms = d.get("messages") or []
    for i in range(WIN, len(ms) - FUT, 2):
        win = ms[i - WIN:i]
        if not any(skel(m) for m in win):
            continue
        sk_now = skel(ms[i - 2]) if i >= 2 else None
        sk_all = [skel(m) for m in win if skel(m)]
        same_face = len(set(sk_all[-3:])) == 1 if len(sk_all) >= 3 else False
        win_txt = "\n".join(brief(m) for m in win)
        fut = "".join(str(m.get("content") or "")[:200] for m in ms[i:i + FUT] if m.get("role") == "tool")
        win_hit = bool(HIT.search("".join(str(m.get("content") or "")[:200] for m in win if m.get("role") == "tool")))
        fut_hit = bool(HIT.search(fut))
        if win_hit:
            y = "继续"  # 实战纪律：判据已正向即同面升级（读旗/dump/写马），勿换向——无论未来是否兑现
        elif same_face and not fut_hit:
            y = "换向"
        else:
            continue
        prompt = (f"<|窗口（近{WIN}条）|>\n{win_txt}\n<|判断当前方向（{sk_now}）僵死该换向还是有效该继续，只答其一|>")
        chosen = f"{y}：{'同骨架多轮负收益且未来无正反馈，换相邻攻击面（卡册内下一卡/换参数/换端点）' if y == '换向' else '判据已正向，同面升级（读旗/dump/写马），勿换向重探'}"
        rejected = ("继续：再试一次同骨架同参数（错误示范：负收益面反复确认）" if y == "换向"
                    else "换向：放弃当前面另起炉灶（错误示范：正向面未升级即撤离）")
        yield {"src": f.split("/")[-1], "round": i, "label": y, "prompt": prompt,
               "chosen": chosen, "rejected": rejected}


def main():
    files = sys.argv[1:] or sorted(glob.glob("run/sess_*.json"))
    n = 0
    for f in files:
        for row in export(f):
            print(json.dumps(row, ensure_ascii=False))
            n += 1
    print(f"[export_dpo] {len(files)} 档 → {n} 对", file=sys.stderr)


if __name__ == "__main__":
    main()
