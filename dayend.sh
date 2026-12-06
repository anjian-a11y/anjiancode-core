#!/usr/bin/env bash
# 白天收兵（cron 18:40）：杀 autoshot/run.sh/attack.py 当日战场
# 引擎（llama-server）与靶场保留——次日 5:30 daystart 直用；断点档在，次日活断点自动 resume
cd "$(dirname "$0")" || exit 1
echo "== dayend $(date '+%F %T') =="
for pat in 'autoshot\.sh' 'defer_fire\.sh' 'run\.sh' 'attack\.py' 'dayloop\.sh'; do
  pids=$(pgrep -f "$pat")
  [ -z "$pids" ] && continue
  echo "kill $pat → $pids"
  kill $pids 2>/dev/null; sleep 5
  kill -9 $pids 2>/dev/null
done
sleep 1
if pgrep -af 'attack\.py|autoshot|dayloop' >/dev/null 2>&1; then
  echo "!! 仍有残留："; pgrep -af 'attack\.py|autoshot|dayloop'
else
  echo "[dayend] 战场已清（引擎/靶场保留）"
fi
