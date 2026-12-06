#!/bin/bash
# 并发扫描发射器（补丁 55 / 计划.txt #10）：GPU 主攻主靶 + CPU 小模型同打副靶
# 用法: ./parallel.sh <主靶> <副靶> [resume]
#   ENGINE_MAIN=bigbang（默认，GPU llama-server:18085）
#   ENGINE_SUB=qwen（默认，Ollama 11434；A3B MoE，VRAM 被 main 占满时自动 spill CPU）
# 两场各自独立 slot/断点/日志/思考流，互斥锁 per-slot 互不挤兑（同引擎双开仍会被同 slot 判定拦下需手动改 slot 名）
# 后置参数 loot=1 / flags=N / VULNS=N 等沿环境变量照常生效（对双场同值）
set -u
cd "$(dirname "$0")" || exit 1
MAIN_T="${1:?用法: ./parallel.sh <主靶> <副靶> [resume]}"
SUB_T="${2:?缺副靶网址}"
MODE="${3:-}"
[ "$MODE" = "resume" ] || MODE=""
MAIN_E="${ENGINE_MAIN:-bigbang}"
SUB_E="${ENGINE_SUB:-qwen}"
RUNDIR=run; mkdir -p "$RUNDIR"
STAMP=$(date +%m%d_%H%M)
MLOG="$RUNDIR/parallel_main_${STAMP}.log"
SLOG="$RUNDIR/parallel_sub_${STAMP}.log"

echo "== 并行发射: [$MAIN_E→main] $MAIN_T  +  [$SUB_E→sub] $SUB_T ${MODE:+($MODE)} =="
THINK_LOG=~/lrn/think_slot_main.md \
ENGINE="$MAIN_E" nohup ./run.sh "$MAIN_T" slot=main ${MODE} >"$MLOG" 2>&1 &
MPID=$!
sleep 10   # 错峰：主场自检/引擎拉起/bigbang 加载先行，避免双 curl 自检链同时挂
THINK_LOG=~/lrn/think_slot_sub.md \
ENGINE="$SUB_E" nohup ./run.sh "$SUB_T" slot=sub ${MODE} >"$SLOG" 2>&1 &
SPID=$!
echo "[main] pid=$MPID  log=$MLOG"
echo "[sub ] pid=$SPID  log=$SLOG"
echo "实时跟进度: tail -F $MLOG $SLOG ；思考流: tail -F ~/lrn/think_slot_main.md ~/lrn/think_slot_sub.md"
wait "$MPID"; echo "[main] 退出码 $? （断点续跑: ./run.sh $MAIN_T slot=main resume）"
wait "$SPID";  echo "[sub ] 退出码 $? （断点续跑: ./run.sh $SUB_T slot=sub resume）"
echo "== 双场战报尾部 =="
tail -8 "$MLOG"; echo "--------"; tail -8 "$SLOG"
