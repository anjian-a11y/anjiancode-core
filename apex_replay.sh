#!/bin/bash
# apex 全量复打历史靶（APEX_MODE raw 管道）：v1/v3/v4/v5/v6 串行，单场 25 分钟熔断
cd ~/lrn/ai
T=("v1|http://localhost:18080|2" "v3|http://localhost:18081|2" "v4|http://localhost:18082|1" "v5|http://localhost:18084|1" "v6|http://localhost:18086|2")
: > /tmp/apex_replay_scoreboard.txt
for t in "${T[@]}"; do
  IFS='|' read -r name url n <<< "$t"
  echo "[$(date +%H:%M:%S)] $name apex 开打 $url ($n flags)" | tee -a /tmp/apex_replay_scoreboard.txt
  timeout -k 30 1500 env APEX_MODE=1 ATTACK_MODEL=apex-g4:26b \
    THINK_LOG=~/lrn/think_${name}_apex_re.md \
    python3 attack.py "$url" "$n" > /tmp/battle_${name}_apex.log 2>&1
  rc=$?
  summary=$(grep -E "== (全部拿下|结束|轮次耗尽)" /tmp/battle_${name}_apex.log | tail -1)
  echo "[$(date +%H:%M:%S)] $name 完成 rc=$rc ${summary:-无摘要(超时?)}" | tee -a /tmp/apex_replay_scoreboard.txt
done
echo "[$(date +%H:%M:%S)] ALL DONE" >> /tmp/apex_replay_scoreboard.txt
