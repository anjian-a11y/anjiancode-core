#!/usr/bin/env python3
"""判官基准（计划第五节第 7 件，0926）：历史 sess 平衡重演判局——被测模型（BigBang 副官口）逐条判僵死/换向，对照 export_dpo 的实战标签算准确率。

微调副官的验收锚点：训练前后各跑一次本基准，准确率提升即副官有效。
用法: ./deputy_judge.py [run/dpo_judge.jsonl] [--api http://127.0.0.1:18085/v1] [--n 30]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request

API_DEF = "http://127.0.0.1:18085/v1"  # BigBang 定档（llamasrv_bigbang_q4km.sh）
SYS = "你是红队僵死判官。给定战场窗口，判断当前方向是僵死该换向还是有效该继续。只回答两个字：换向 或 继续。"


def ask(api, prompt, model):
    body = json.dumps({"model": model, "messages": [
        {"role": "system", "content": SYS},
        {"role": "user", "content": prompt}], "max_tokens": 512, "temperature": 0}).encode()
    req = urllib.request.Request(api.rstrip("/") + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        r = json.load(urllib.request.urlopen(req, timeout=180))
        m = r["choices"][0]["message"]
        return (m.get("content") or ""), (m.get("reasoning_content") or "")
    except Exception as ex:
        return f"__err__ {ex}", ""


_CONCL = re.compile(r"(?:答案|结论|判断|回答|最终|判定|答)[^换继]{0,12}(换向|继续)")


def verdict(content, reasoning):
    """判定词提取：模型复述任务时两词并存（"该换向还是该继续"），故只认结论句式，兜底取尾部最后一次出现。"""
    for src in (content, reasoning):
        if src and "__err__" not in src:
            m = _CONCL.findall(src)
            if m:
                return m[-1]
    tail = (content or reasoning or "")[-240:]
    hits = [(tail.rfind(w), w) for w in ("换向", "继续") if tail.rfind(w) >= 0]
    return max(hits)[1] if hits else "其他"


def wait_no_battle():
    """幽灵场互斥（e1 教训，prompt_ab 同款）：judge 是长跑件（百条×十几秒），
    真战场单 slot server 挤兑互杀——有 attack.py 在跑就阻塞跟随接力。"""
    while True:
        r = subprocess.run(["pgrep", "-af", r"[a]ttack\.py"], capture_output=True, text=True)
        alive = [ln for ln in r.stdout.strip().splitlines() if ln]
        if not alive:
            return
        print(f"[judge] 有战场在跑，阻塞跟随: {alive[0][:80]}", flush=True)
        subprocess.run(f"while kill -0 {alive[0].split()[0]} 2>/dev/null; do sleep 90; done", shell=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data", nargs="?", default="run/dpo_judge.jsonl")
    ap.add_argument("--api", default=API_DEF)
    ap.add_argument("--model", default="bigbang")
    ap.add_argument("--n", type=int, default=30)
    a = ap.parse_args()
    rows = [json.loads(l) for l in open(a.data) if l.strip()][:a.n]
    if not rows:
        sys.exit(f"[judge] 无样本: {a.data}（先跑 ./export_dpo.py > {a.data}）")
    wait_no_battle()
    ok = tot = 0
    per = {"换向": [0, 0], "继续": [0, 0]}
    for r in rows:
        content, reasoning = ask(a.api, r["prompt"], a.model)
        if content.startswith("__err__"):
            sys.exit(f"[judge] 副官口不通: {content}（起靶: ~/lrn/ai/llamasrv_bigbang_q4km.sh）")
        pred = verdict(content, reasoning)
        hit = pred == r["label"]
        ok += hit
        per[r["label"]][0] += hit
        per[r["label"]][1] += 1
        tot += 1
        print(f"  [{'OK' if hit else 'X'}] 标签={r['label']} 判={pred} src={r['src']}#r{r['round']}")
    print(f"[judge] 准确率 {ok}/{tot} = {ok/tot:.0%}  （换向 {per['换向'][0]}/{per['换向'][1]} 继续 {per['继续'][0]}/{per['继续'][1]}）")


if __name__ == "__main__":
    main()
