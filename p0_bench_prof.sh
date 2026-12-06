#!/bin/bash
# Phase 0b：用 llama-bench（自然退出）采 kernel 时间线
set -u
OUT="${1:?输出目录}"
BIN=~/lrn/llama-prism-src/build/bin
MODEL=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
export LD_LIBRARY_PATH=$BIN:/opt/rocm-7.2.4/lib
mkdir -p "$OUT"; rm -f "$OUT"/*.csv "$OUT"/*.json 2>/dev/null
pkill -f "llama-server.*18099" 2>/dev/null; sleep 2

PROF=/opt/rocm-7.2.4/bin/rocprofv3

echo "== 先测无 profiler 的基线（同一环境）=="
$BIN/llama-bench -m "$MODEL" -p 0 -n 128 -r 2 -ngl 99 -fa 1 -t 8 2>&1 | grep -E "pp|tg|model" | head -4

echo "== 带 profiler 采 kernel（关 graphs）=="
GGML_CUDA_DISABLE_GRAPHS=1 GGML_HIP_DISABLE_GRAPHS=1 \
$PROF --kernel-trace -f csv -d "$OUT" -o trace -- \
  $BIN/llama-bench -m "$MODEL" -p 0 -n 64 -r 1 -ngl 99 -fa 1 -t 8 \
  > "$OUT/bench.log" 2>&1
echo "退出码 $?"
ls -lh "$OUT"/*.csv 2>/dev/null | awk '{print $5, $9}'
tail -3 "$OUT/bench.log"
