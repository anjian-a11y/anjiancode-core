#!/bin/bash
# 验证链：等 8090 收场 → 8983（solr log4j）→ 7001（weblogic）串行全新开跑
cd ~/lrn/ai
echo "[chain] $(date +%H:%M:%S) 等 8090 场收场..."
while pgrep -f 'attack.py http://127.0.0.1:8090' >/dev/null 2>&1; do sleep 20; done
echo "[chain] $(date +%H:%M:%S) 8090 已收场，sleep 15s 清 slot"
sleep 15
for T in 8983 7001; do
  S=run/sess_bigbang_127_0_0_1_${T}.json
  [ -f "$S" ] && mv "$S" "${S%.json}_pre0927ver.bak"
  echo "[chain] $(date +%H:%M:%S) 发射 $T（全新 sess）"
  timeout -k 30 1500 ./run.sh http://127.0.0.1:${T} > run/verify_${T}_$(date +%m%d_%H%M).log 2>&1
  echo "[chain] $(date +%H:%M:%S) $T 收场 rc=$?"
  sleep 15
done
echo "[chain] $(date +%H:%M:%S) 验证链全部结束"
