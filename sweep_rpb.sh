#!/bin/bash
# 扫 (nwarps, rows_per_block)：PQ2_0 单列，RDNA3。用 llama-bench 的紧信号。
set -u
SRC=~/lrn/llama-prism-src
F=$SRC/ggml/src/ggml-cuda/mmvq.cu
BIN=$SRC/build/bin
M=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
OUT=~/lrn/ai/sweep_rpb.txt
: > "$OUT"

for PAIR in "$@"; do
  NW=${PAIR%x*}; RPB=${PAIR#*x}
  sed -i "s|/\*PQ2_RDNA3_NWARPS\*/ [0-9]*|/*PQ2_RDNA3_NWARPS*/ $NW|" "$F"
  sed -i "s|/\*PQ2_RDNA3_RPB\*/ [0-9]*|/*PQ2_RDNA3_RPB*/ $RPB|" "$F"
  if ! TMPDIR=~/tmp cmake --build "$SRC/build" --target ggml-hip -j 8 > ~/lrn/ai/sweep_rpb_build.log 2>&1; then
    echo "nw=$NW rpb=$RPB 编译失败" | tee -a "$OUT"; continue
  fi
  R=$(bash ~/lrn/ai/safe_gpu.sh 280 "$BIN/llama-bench" -m "$M" -p 0 -n 256 -r 4 -ngl 99 -fa 1 -t 8 2>/dev/null | grep tg256 | sed 's/.*| //')
  echo "nw=$NW rpb=$RPB  $R" | tee -a "$OUT"
done
echo DONE >> "$OUT"
