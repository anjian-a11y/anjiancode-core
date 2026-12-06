#!/bin/bash
# 串联漏斗发射链（攻击链全自动）: preflight(指纹注卡) → autoshot(fire直发) → 战果卡回灌 → run.sh(模型只打残差)
# 模型层任务从"打整场"降为"打自动化啃不动的残差"；确定性部分毫秒级零方差。
set -u
cd "$(dirname "$0")"
T=${1:?用法: ./launch.sh <url> [run.sh其余参数]}
shift

echo "[launch 1/4] preflight 指纹→注卡"
./preflight.py "$T"

echo "[launch 2/4] autoshot fire 全卡直发"
./autoshot.py "$T"

echo "[launch 3/4] 战果卡回灌 skill_auto_index"
./venv/bin/python - "$T" <<'PYEOF'
import json, re, sys
T = sys.argv[1]
m = re.match(r'https?://([^/:]+)(?::(\d+))?', T)
host, port = m.group(1), m.group(2) or "80"
nl = f"{host}:{port}"
fp = f"run/autoshot_{host}_{port}.json"
rep = json.load(open(fp))
cards = []
for c in rep["cards"]:
    key, verdict = c["key"], c["verdict"]
    if verdict.startswith("实锤"):
        ok = "; ".join(s["tag"] for s in c["steps"] if s.get("hit"))
        cards.append(f"[chain卡·fire战果 {nl} {key} 已实锤勿重打]\nsrc: autoshot {fp}\n"
                     f"action: 1. {key} 自动链已实锤({ok}), 模型层勿重复发弹。2. 直接升级: 写马/读旗/内网横向。")
    elif verdict and not verdict.startswith("探测命中"):
        bad = "; ".join(f"{s['tag']}×" for s in c["steps"] if not s.get("hit")) or verdict
        cards.append(f"[chain卡·fire战果 {nl} {key} 半命中待差分]\nsrc: autoshot {fp}\n"
                     f"action: 指纹命中但 fire 未闭环({bad})。差分方向: 参数变形/环境前提缺失, 参考 playbook {key} 卡 action 手发并核对判据。")
if cards:
    with open("skill_auto_index.txt", encoding="utf-8", errors="ignore") as f:
        raw = f.read()
    keep = [p for p in raw.split("\x00") if f"fire战果 {nl}" not in p[:120]]  # 清同靶旧战果卡防堆积
    with open("skill_auto_index.txt", "w", encoding="utf-8") as f:
        f.write("\x00".join(keep) + "\x00" + "\x00".join(cards))
    print(f"[launch] 回灌 {len(cards)} 张战果卡(旧卡已清)")
else:
    print("[launch] 无战果卡(全 miss, 模型层裸打)")
PYEOF

echo "[launch 3.5/4] 常驻守护自起(已起则跳过): rag_push 链态推卡 + fail_watch net 主桶换出口"
pgrep -f "rag_push.py --interval"  >/dev/null || nohup ./rag_push.py  --interval 30 >>run/rag_push.log  2>&1 &
pgrep -f "fail_watch.py --interval" >/dev/null || nohup ./fail_watch.py --interval 30 >>run/fail_watch.log 2>&1 &

echo "[launch 4/4] run.sh 模型层打残差"
# 非交互(管道/cron/后台)时 run.sh 的 read 挂起: 喂空行走标准打法; 交互终端直传
if [ -t 0 ]; then
    exec ./run.sh "$T" "$@"
else
    echo '' | ./run.sh "$T" "$@"
fi
