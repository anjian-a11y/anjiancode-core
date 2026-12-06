#!/usr/bin/env python3
"""机器自搜变体（增值5 压轴）：SYSTEM 自变异 → A/B 夜跑 → 差分择优。

四命令纯件（夜班 shell 编排循环，本件不内嵌长等待）：
  --init            dump attack.py 底稿 → run/evolve/champion.txt（冠军种子）
  --mutate [标签]    冠军→候选：BigBang 自举改写自由区 + 硬护栏校验（锁定区
                    逐字不动/契约 token 存活/长度带内），落 run/ab/evo_<标签>.txt
  --judge <vkey>    解析双臂 idx json 出差分 fitness；变体净胜 ≥1 靶 → 升冠
                    （champion.txt 换新 + 版本化存档 + lineage 记账）
  --patch [vkey]    升冠反哺半自动（计划926 五.4）：holdout 双验（净差 <0 =
                    过拟合警报拒产，--force 可越）→ 产渲染层 unified diff 供
                    人移植自由区行。不整段 apply：SYSTEM 源码段是条件分支拼接
                    （localhost/real-site），champion 是 localhost 渲染全文，
                    整段替换会丢 real-site 分支=实战回退

holdout 双验环（升冠后）：./prompt_ab.py --run run/ab/<vkey>.txt --holdout
（盲测 8 靶双臂，臂目录 _h 后缀隔离）→ 晨起 ./prompt_evolve.py --patch <vkey>。

纪律：战场占用时 mutate 拒跑（单 slot server 挤兑互杀，e1 教训）。
"""
import datetime
import difflib
import json
import os
import re
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from prompt_ab import ABROOT, PY

EVO = os.path.join(HERE, "run", "evolve")
ENGINE = "http://127.0.0.1:18085"
# 锁定区=有解析器/验证器消费的契约段（铁律/Mission/HYP 台账/纪律血泪/submit 系）；
# 自由区=指导性文本（Known intel/Strategy/次序/Auth bias），无消费者变异安全
FREE_PREFIX = ("Known intel:", "Strategy:", "Then test", "Auth bias:")
CONTRACT_TOKENS = ("submit_vuln", "submit_loot", "HYP+", "search_docs",
                   "secret_scan", "{TARGET}")

MUTATE_PROMPT = """你是渗透测试 agent 的 SYSTEM prompt 优化器。下面底稿中只允许改写 [FREE] 段
（Known intel / Strategy / 攻击次序 / Auth bias）；[LOCKED] 段必须原样保留逐字不动。
优化目标：让 agent 用更少轮次锁定突破口。可用手段：压缩冗词、把高价值指令前置、
改强调方式、调 [FREE] 段间顺序、措辞更锋利。禁止：改动任何 [LOCKED] 行、删掉
{TARGET} 占位符或 submit_vuln/submit_loot/HYP+ 等契约 token、总长度超过原文 1.2 倍。
直接输出改写后的完整底稿（保持一行一段格式，不要任何解释）。

"""


def is_free(line):
    return line.startswith(FREE_PREFIX)


def load_champion():
    p = os.path.join(EVO, "champion.txt")
    if not os.path.isfile(p):
        raise SystemExit("!! 无冠军种子，先 --init")
    return open(p, encoding="utf-8").read().rstrip("\n")


def battle_busy():
    r = subprocess.run(["pgrep", "-af", "[a]ttack\\.py|[p]rompt_ab"],
                       capture_output=True, text=True, check=False)
    return r.stdout.strip()


def init():
    os.makedirs(EVO, exist_ok=True)
    r = subprocess.run([PY, os.path.join(HERE, "prompt_ab.py"), "--dump-system"],
                       capture_output=True, text=True, check=True)
    open(os.path.join(EVO, "champion.txt"), "w", encoding="utf-8").write(r.stdout.rstrip("\n") + "\n")
    print(f"[evo] 冠军种子已落 {EVO}/champion.txt（{len(r.stdout)} 字符）")


def mutate(tag):
    if battle_busy():
        raise SystemExit(f"!! 战场占用中（单 slot 挤兑互杀），夜班空窗再 mutate:\n{battle_busy()[:200]}")
    champ = load_champion()
    lines = champ.split("\n")
    marked = "\n".join(f"{'[FREE]   ' if is_free(ln) else '[LOCKED] '} {ln}" for ln in lines)
    body = json.dumps({"messages": [{"role": "user", "content": MUTATE_PROMPT + marked}],
                       "max_tokens": 8192, "temperature": 0.8,
                       "chat_template_kwargs": {"enable_thinking": False}}).encode()
    req = urllib.request.Request(f"{ENGINE}/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        cand = json.load(r)["choices"][0]["message"]["content"].strip()
    # 硬护栏（不信任 LLM，代码层收口）
    locked = [ln for ln in lines if not is_free(ln)]
    pos = [cand.find(ln) for ln in locked]
    assert all(p >= 0 for p in pos), "锁定行被改写——候选作废"
    assert pos == sorted(pos), "锁定行顺序被打乱——候选作废"
    assert all(t in cand for t in CONTRACT_TOKENS), "契约 token 丢失——候选作废"
    assert 0.7 * len(champ) <= len(cand) <= 1.3 * len(champ), "长度出带——候选作废"
    tag = tag or datetime.datetime.now().strftime("%m%d_%H%M")
    os.makedirs(ABROOT, exist_ok=True)
    open(os.path.join(ABROOT, f"evo_{tag}.txt"), "w", encoding="utf-8").write(cand + "\n")
    print(f"[evo] 候选 evo_{tag} 过护栏：锁定 {len(locked)} 行逐字不动，"
          f"len {len(champ)}→{len(cand)}；夜跑: ./prompt_ab.py --run run/ab/evo_{tag}.txt --targets 0,1,2")


def _arm(name):
    d = os.path.join(ABROOT, name)
    out = {}
    for f in os.listdir(d) if os.path.isdir(d) else []:
        m = re.match(r"(\d+)_.+\.json$", f)
        if m:
            out[int(m.group(1))] = json.load(open(os.path.join(d, f)))
    return out


def judge(vkey):
    base, var = _arm("_baseline"), _arm(vkey)
    assert var, f"!! {vkey} 臂无结果"
    rows = []
    for i in sorted(set(base) & set(var)):
        b, v = base[i], var[i]
        if b.get("error") or v.get("error"):
            continue
        bs = 1 if b.get("hit") else 0  # timeout(None)=0 保守：同预算拖沓即没拿到
        vs = 1 if v.get("hit") else 0
        rows.append((i, bs, vs))
    diff = sum(v for _, _, v in rows) - sum(b for _, b, _ in rows)
    detail = " ".join(f"{i}:{'=' if b == v else ('+' if v else '-')}" for i, b, v in rows)
    if diff >= 1:
        cand = os.path.join(ABROOT, f"{vkey}.txt")
        assert os.path.isfile(cand), f"!! 候选文件不在: {cand}"
        os.makedirs(EVO, exist_ok=True)
        vers = [f for f in os.listdir(EVO) if re.match(r"champion_v\d+\.txt$", f)]
        ver = len(vers) + 1
        txt = open(cand, encoding="utf-8").read()
        open(os.path.join(EVO, f"champion_v{ver}.txt"), "w", encoding="utf-8").write(txt)  # 版本存档
        open(os.path.join(EVO, "champion.txt"), "w", encoding="utf-8").write(txt)  # 升冠
        with open(os.path.join(EVO, "lineage.jsonl"), "a", encoding="utf-8") as lf:
            lf.write(json.dumps({"ts": f"{datetime.datetime.now():%F %T}", "vkey": vkey,
                                 "diff": diff, "detail": detail, "n": len(rows)},
                                ensure_ascii=False) + "\n")
        print(f"[evo] {vkey} 净胜 {diff:+d}（{detail}）→ 升冠\n"
              f"      holdout 双验夜跑: ./prompt_ab.py --run run/ab/{vkey}.txt --holdout\n"
              f"      晨起产合入 diff: ./prompt_evolve.py --patch {vkey}")
    else:
        print(f"[evo] {vkey} 差分 {diff:+d}（{detail}）不升冠——弃，champion 不动")


def patch(vkey=None, force=False):
    """升冠 → holdout 双验 → 渲染层 diff（计划926 五.4 反哺半自动化）。

    不做一键 git apply：SYSTEM 源码段是条件分支拼接（localhost 预设账号 vs
    real-site 纪律），champion 是 localhost 条件下的渲染全文，整段 apply 会丢
    real-site 分支=实战回退。渲染层 diff 供人只把自由区行（Known intel/
    Strategy/Then test/Auth bias）移植进 attack.py 对应源码行——锁定区
    mutate 硬护栏保证逐字未动，无需移植。"""
    if not vkey:
        lin = os.path.join(EVO, "lineage.jsonl")
        assert os.path.isfile(lin), "!! 无 lineage——先 --judge 升冠"
        vkey = json.loads(open(lin, encoding="utf-8").readlines()[-1])["vkey"]
    b, v = _arm("_baseline_h"), _arm(f"{vkey}_h")
    assert v, (f"!! {vkey}_h 无 holdout 结果——先夜跑:\n"
               f"   ./prompt_ab.py --run run/ab/{vkey}.txt --holdout")
    rows = [(i, 1 if b.get(i, {}).get("hit") else 0, 1 if x.get("hit") else 0)
            for i, x in sorted(v.items())
            if not b.get(i, {}).get("error") and not x.get("error")]
    diff_h = sum(x for _, _, x in rows) - sum(y for _, y, _ in rows)
    detail = " ".join(f"{i}:{'=' if y == x else ('+' if x else '-')}" for i, y, x in rows)
    if diff_h < 0 and not force:
        raise SystemExit(f"!! holdout 净差 {diff_h:+d}（{detail}）= 过拟合警报，拒绝产 diff"
                         f"（BENCHES 涨 HOLDOUT 跌；确要强推加 --force）")
    r = subprocess.run([PY, os.path.join(HERE, "prompt_ab.py"), "--dump-system"],
                       capture_output=True, text=True, check=True)
    lines = list(difflib.unified_diff(r.stdout.rstrip("\n").split("\n"),
                                      load_champion().split("\n"),
                                      fromfile="attack.py SYSTEM 现行(渲染层)",
                                      tofile=f"champion({vkey})", lineterm=""))
    fp = os.path.join(EVO, f"champion_{vkey}.diff")
    open(fp, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(f"[evo] holdout 双验 {'不跌/同涨 ✓' if diff_h >= 0 else f'跌 {diff_h}（--force 强推）'}"
          f"（{detail}）\n[evo] 渲染层 diff 已落 {fp}（{len(lines)} 行）\n"
          f"      人裁决移植：只搬自由区行进 attack.py 源码对应行；锁定区逐字未动、real-site 分支不受影响")


def main():
    argv = sys.argv[1:]
    if "--init" in argv:
        init()
    elif "--mutate" in argv:
        nxt = argv[argv.index("--mutate") + 1:] if len(argv) > argv.index("--mutate") + 1 else []
        mutate(nxt[0] if nxt and not nxt[0].startswith("-") else None)
    elif "--judge" in argv:
        judge(argv[argv.index("--judge") + 1])
    elif "--patch" in argv:
        nxt = argv[argv.index("--patch") + 1:] if len(argv) > argv.index("--patch") + 1 else []
        patch(nxt[0] if nxt and not nxt[0].startswith("-") else None, "--force" in argv)
    else:
        print(__doc__)
        print(f"python: {PY}")


if __name__ == "__main__":
    main()
