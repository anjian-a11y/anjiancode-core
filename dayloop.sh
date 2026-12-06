#!/usr/bin/env bash
# 白天轮打循环（daystart.sh 发射段调用，0923 修白天空档）
# 0923 实录：daystart 单发一轮 autoshot，05:30 发射 06:05 打完即停，空转到 18:40
# 本脚本：打完一轮歇 5 分钟再发，直到 dayend 18:40 杀本进程收兵（模式 'dayloop\.sh'）
cd ~/lrn/ai || exit 1
LOG="run/autoshot_day_$(date +%m%d_%H%M).log"
echo "[dayloop] 开班 $(date '+%F %T')" >> "$LOG"
while :; do
  ./autoshot.sh day_range.txt >> "$LOG" 2>&1
  echo "[dayloop] 一轮打完 $(date '+%T')，歇 5 分钟再发" >> "$LOG"
  sleep 300
done
