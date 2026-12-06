#!/bin/bash
# tg 速度测量：固定口径，多次重复取均值
# 用法: bench_tg.sh [tag]
set -u
TAG="${1:-now}"
BIN=~/lrn/llama-prism-src/build/bin
MODEL=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
export LD_LIBRARY_PATH=$BIN:/opt/rocm-7.2.4/lib

pkill -f "llama-server.*18099" 2>/dev/null; sleep 1

echo "== $TAG =="
$BIN/llama-bench -m "$MODEL" -p 0 -n 128 -r 3 -ngl 99 -fa 1 -t 8 2>/dev/null \
  | grep -E "tg128|pp512" | sed 's/^ *//'
